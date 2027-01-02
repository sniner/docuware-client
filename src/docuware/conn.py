from __future__ import annotations

import json as stdjson
import logging
import os
import threading
import urllib.parse as urlparse
from typing import Any, Self

import httpx2

from docuware import cijson, errors, parser, types, utils
from docuware.const import ACCEPT_JSON, ACCEPT_TEXT, BASE_HEADERS

log = logging.getLogger(__name__)

# Seconds. DocuWare Cloud can be slow on the first requests after login.
_DEFAULT_TIMEOUT = 30.0


def _timeout_from_env() -> float:
    value = os.environ.get("DW_TIMEOUT")
    if not value:
        return _DEFAULT_TIMEOUT
    try:
        return float(value)
    except ValueError:
        raise errors.DataError(
            f"DW_TIMEOUT must be a number of seconds, found {value!r}",
        ) from None


def _rewind_files(files: dict[str, Any]) -> bool:
    """Rewind file-like objects in an httpx2 ``files`` mapping for a retry.

    Returns False if any stream cannot be rewound (already closed, pipe,
    …) — in that case the request must not be retried, because the first
    attempt has consumed the stream and a retry would upload empty content.
    """
    for value in files.values():
        fileobj: Any = value
        if isinstance(value, tuple):
            if len(value) < 2:
                continue
            fileobj = value[1]
        if fileobj is None or isinstance(fileobj, (bytes, str)):
            continue
        try:
            fileobj.seek(0)
        except (AttributeError, OSError, ValueError):
            return False
    return True


def _server_message(resp: httpx2.Response) -> str | None:
    """Extract DocuWare's 'Message' field from a JSON error response, if present."""
    try:
        return resp.json().get("Message") or None
    except (ValueError, AttributeError):  # no JSON, or not an object
        return None


def _raise_for_status(resp: httpx2.Response, url: str, verb: str) -> None:
    """Raise for a non-2xx response: ResourceNotFoundError on 404, ResourceError otherwise."""
    if resp.is_success:
        return
    msg = _server_message(resp)
    error_cls = (
        errors.ResourceNotFoundError if resp.status_code == 404 else errors.ResourceError
    )
    raise error_cls(
        f"{verb} {resp.status_code}" + (f": {msg}" if msg else ""),
        url=url,
        status_code=resp.status_code,
        server_message=msg,
    )


class Connection(types.ConnectionP):
    def __init__(
        self,
        base_url: str,
        case_insensitive: bool = True,
        verify_certificate: bool = True,
        authenticator: types.AuthenticatorP | None = None,
        timeout: float | None = None,
    ):
        self.base_url = base_url
        self.verify_certificate = verify_certificate
        self.session = httpx2.Client(
            verify=verify_certificate,
            timeout=httpx2.Timeout(
                timeout if timeout is not None else _timeout_from_env()
            ),
        )
        self.authenticator = authenticator
        self._case_insensitive = case_insensitive
        # Reentrant: an on_token_refresh callback may use the client itself
        self._renew_lock = threading.RLock()
        self._renewals = 0

    def _renew_authentication(self, seen: int) -> None:
        """Authenticate again unless another thread has done so since ``seen``.

        ``seen`` is the value of ``_renewals`` before the rejected request was sent.
        DocuWare revokes all tokens of a login when a refresh token is used twice,
        so threads that are rejected at the same time must share one refresh.
        """
        with self._renew_lock:
            if self.authenticator and self._renewals == seen:
                self.session = self.authenticator.authenticate(self)
                self._renewals += 1

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def make_path(self, path: str, query: dict[str, str]) -> str:
        u = urlparse.urlsplit(path)
        q = "&".join(
            ([u.query] if u.query else [])
            + [
                f"{urlparse.quote_plus(k)}={urlparse.quote_plus(v)}"
                for k, v in query.items()
            ],
        )
        return urlparse.urlunsplit(u._replace(query=q))

    def make_url(self, path: str, query: dict[str, str] | None = None) -> str:
        if query:
            path = self.make_path(path, query)
        return urlparse.urljoin(self.base_url, path)

    def _request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
        files: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx2.Response:
        headers = {**BASE_HEADERS, **headers} if headers else BASE_HEADERS
        content = data if isinstance(data, (bytes, str)) else None
        form_data = data if isinstance(data, dict) else None
        kwargs: dict[str, Any] = {
            "headers": headers,
            "json": json,
            "data": form_data,
            "content": content,
            "files": files,
            "params": params,
        }
        renewals = self._renewals
        with errors.translate_transport_errors(url):
            resp = self.session.request(method, url, **kwargs)
        if resp.status_code in (401, 403) and self.authenticator:
            if files and not _rewind_files(files):
                log.warning(
                    "Not retrying %s %s after %s: upload stream cannot be rewound",
                    method,
                    url,
                    resp.status_code,
                )
                return resp
            try:
                self._renew_authentication(renewals)
            except errors.RenewalNotPossibleError:
                if resp.status_code == 403:
                    # Probably missing rights, the caller needs the server's message
                    return resp
                raise
            with errors.translate_transport_errors(url):
                resp = self.session.request(method, url, **kwargs)
        return resp

    def _send(self, method: str, path: str, **request: Any) -> httpx2.Response:
        """Send a request and raise for any other status than success."""
        url = self.make_url(path)
        resp = self._request(method, url, **request)
        _raise_for_status(resp, url, method)
        return resp

    def _decode(self, resp: httpx2.Response) -> Any:
        loads = cijson.loads if self._case_insensitive else stdjson.loads
        return loads(resp.text)

    def post(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
        files: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx2.Response:
        return self._send(
            "POST",
            path,
            headers=headers,
            json=json,
            data=data,
            files=files,
            params=params,
        )

    def post_json(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
        params: dict[str, str] | None = None,
    ) -> Any:
        headers = {**(headers or {}), **ACCEPT_JSON}
        return self._decode(self.post(path, headers, json, data, params=params))

    def post_text(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
        params: dict[str, str] | None = None,
    ) -> str:
        headers = {**(headers or {}), **ACCEPT_TEXT}
        return self.post(path, headers, json, data, params=params).text

    def put(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
    ) -> httpx2.Response:
        return self._send(
            "PUT",
            path,
            headers=headers,
            params=params,
            json=json,
            data=data,
        )

    def put_json(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
    ) -> Any:
        headers = {**(headers or {}), **ACCEPT_JSON}
        return self._decode(self.put(path, headers, params, json, data))

    def put_text(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
    ) -> str:
        headers = {**(headers or {}), **ACCEPT_TEXT}
        return self.put(path, headers, params, json, data).text

    def get(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx2.Response:
        return self._send(
            "GET",
            path,
            headers=headers,
            params=params,
        )

    def get_json(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> Any:
        headers = {**(headers or {}), **ACCEPT_JSON}
        return self._decode(self.get(path, headers, params))

    def get_text(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> str:
        headers = {**(headers or {}), **ACCEPT_TEXT}
        return self.get(path, headers, params).text

    def delete(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx2.Response:
        return self._send(
            "DELETE",
            path,
            headers=headers,
            params=params,
        )

    def get_bytes(
        self,
        path: str,
        mime_type: str | None = None,
        params: dict[str, str] | None = None,
    ) -> types.Download:
        headers = {"Accept": mime_type or "*/*"}
        return self._to_download(self.get(path, headers, params), path)

    def post_bytes(
        self,
        path: str,
        mime_type: str | None = None,
        json: dict[str, Any] | None = None,
    ) -> types.Download:
        headers = {"Accept": mime_type or "*/*"}
        return self._to_download(self.post(path, headers, json), path)

    def _to_download(self, resp: httpx2.Response, path: str) -> types.Download:
        content_type = resp.headers.get("Content-Type", "application/octet-stream")
        content_length = resp.headers.get("Content-Length")
        filename = parser.content_disposition_filename(
            resp.headers.get("Content-Disposition", ""),
        )
        # Content-Length refers to the wire size; httpx2 decompresses
        # encoded bodies, so the check only holds for identity encoding.
        if (
            content_length
            and "Content-Encoding" not in resp.headers
            and len(resp.content) != int(content_length)
        ):
            raise errors.ResourceError(
                f"Unexpected content length: expected {content_length}, got {len(resp.content)}",
                url=self.make_url(path),
                status_code=resp.status_code,
            )
        return types.Download(
            data=resp.content,
            content_type=content_type,
            filename=utils.sanitize_filename(filename),
        )
