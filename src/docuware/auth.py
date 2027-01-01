from __future__ import annotations

import hashlib
import http.server
import logging
import secrets
import threading
import urllib.parse
import warnings
import webbrowser
from abc import ABC, abstractmethod
from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any, ClassVar

import httpx2

from docuware import cijson, errors, oauth, persistence, types
from docuware.conn import _raise_for_status
from docuware.const import ACCEPT_JSON, BASE_HEADERS

log = logging.getLogger(__name__)

__all__ = [
    "Authenticator",
    "BearerAuth",
    "ClientCredentialsAuthenticator",
    "OAuth2Authenticator",
    "PasswordGrantAuthenticator",
    "PkceAuthenticator",
    "TokenAuthenticator",
]


class BearerAuth(httpx2.Auth):
    def __init__(self, token: str) -> None:
        self.token = token

    def auth_flow(
        self,
        request: httpx2.Request,
    ) -> Generator[httpx2.Request, httpx2.Response, None]:
        request.headers["Authorization"] = f"Bearer {self.token}"
        yield request


@dataclass
class _SaveToStore:
    """Refresh callback that saves the bundle, then runs the caller's own callback.

    A class and not a closure, so that :meth:`Authenticator.add_store` recognises
    its own callback and replaces it instead of nesting it.
    """

    store: persistence.CredentialStore
    options: dict[str, Any]
    user_callback: Callable[[dict[str, Any]], None] | None

    def __call__(self, bundle: dict[str, Any]) -> None:
        try:
            self.store.save({**bundle, **self.options})
        except OSError as exc:
            log.warning("Failed to save rotated credentials: %s", exc)
        if self.user_callback is not None:
            self.user_callback(bundle)


class Authenticator(ABC, types.AuthenticatorP):
    """Base class for all auth strategies.

    Subclasses declare their OAuth2 grant type via :attr:`METHOD`, which doubles
    as the discriminator in persisted credential bundles. :meth:`to_bundle` and
    :meth:`from_bundle` round-trip the authenticator's persistent state through
    a :class:`~docuware.CredentialStore`.
    """

    METHOD: ClassVar[str] = ""

    #: Whether login() can obtain new tokens after the stored ones were rejected.
    _CAN_LOG_IN_AGAIN: ClassVar[bool] = False

    #: Optional callback invoked by token-rotating subclasses (Pkce, Token)
    #: after a successful refresh, with the full bundle (see :meth:`to_bundle`).
    #: Defined here so callers can wire it polymorphically; non-rotating
    #: subclasses simply never invoke it.
    on_token_refresh: Callable[[dict[str, Any]], None] | None = None

    @abstractmethod
    def authenticate(self, conn: types.ConnectionP) -> httpx2.Client: ...

    def add_store(
        self,
        store: persistence.CredentialStore,
        **options: Any,
    ) -> None:
        """Wire on_token_refresh to persist rotated bundles to ``store``.

        Keyword args in ``options`` are merged into the bundle on every save —
        typically ``url=...`` so the persisted file is self-contained and can
        be reloaded by :func:`docuware.connect` without an explicit URL arg.
        On key collision, ``options`` win over bundle fields.

        No-op for non-rotating authenticators (the callback simply never fires).
        A callback set by the caller stays active and runs after the save. Calling
        this method again replaces the store.
        """
        callback = self.on_token_refresh
        if isinstance(callback, _SaveToStore):
            callback = callback.user_callback
        self.on_token_refresh = _SaveToStore(store, options, callback)

    def _resume(self, bundle: dict[str, Any]) -> bool:
        """Continue a stored login, return whether ``bundle`` was usable."""
        return False

    @abstractmethod
    def login(self, conn: types.ConnectionP) -> None: ...

    @abstractmethod
    def logoff(self, conn: types.ConnectionP) -> None: ...

    def to_bundle(self) -> dict[str, Any]:
        """Serialize persistent state to a credential bundle.

        Subclasses override to add auth-method-specific fields. The top-level
        ``method`` key is always included.
        """
        return {"method": self.METHOD}

    @classmethod
    def from_bundle(cls, bundle: dict[str, Any]) -> Authenticator:
        """Reconstruct an authenticator from a credential bundle.

        Default implementation rejects with NotImplementedError; subclasses
        that support persistence override.
        """
        raise NotImplementedError(
            f"{cls.__name__} does not support reconstruction from a credential bundle",
        )

    # auth=None in _get() and _post(): a login request carries no token, and
    # clearing session.auth instead would affect requests of other threads.

    def _get(self, conn: types.ConnectionP, path: str) -> dict:
        url = conn.make_url(path)
        resp = conn.session.get(url, headers={**BASE_HEADERS, **ACCEPT_JSON}, auth=None)
        _raise_for_status(resp, url, "GET")
        return cijson.loads(resp.text)

    def _post(
        self,
        conn: types.ConnectionP,
        path: str,
        headers: dict[str, str] | None = None,
        data: Any | None = None,
    ) -> dict:
        url = conn.make_url(path)
        headers = {**BASE_HEADERS, **(headers or {}), **ACCEPT_JSON}
        with errors.translate_transport_errors(url):
            resp = conn.session.post(
                url,
                headers=headers,
                data=data,
                auth=None,  # type: ignore[arg-type]
            )
        _raise_for_status(resp, url, "POST")
        return cijson.loads(resp.text)

    def _apply_token(self, conn: types.ConnectionP, token: str | None) -> None:
        """Send ``token`` with all further requests of the connection, None for no token."""
        conn.session.auth = BearerAuth(token) if token else None  # type: ignore[assignment]


class _GrantAuthenticator(Authenticator):
    """Base for grants that get a new access token with permanent credentials.

    There is no refresh token: after a 401/403 the same grant runs again.
    Subclasses supply the grant's parameters.
    """

    #: Message of the AccountError if the server rejects the credentials
    _REJECTED_MSG: ClassVar[str]

    access_token: str | None = None

    @abstractmethod
    def _grant_data(self) -> dict[str, Any]:
        """Form fields of the token request."""

    def _get_access_token(self, conn: types.ConnectionP) -> str:
        """Discover the token endpoint and run the grant against it.

        Resolves the Identity Service via KBA-37505 (IdentityServiceInfo → OIDC
        discovery → token endpoint). Discovery failures raise
        :class:`errors.OAuthDiscoveryError`, rejected credentials
        :class:`errors.AccountError`.
        """
        data = self._grant_data()
        log.debug("Requesting access token (%s grant)", data["grant_type"])
        _, oidc = oauth._discover_oidc(
            conn.base_url,
            fetch_json=lambda url: self._get(conn, url),
        )
        path = oidc.get("token_endpoint")
        if not path:
            raise errors.OAuthDiscoveryError(
                "token_endpoint missing in OpenID Connect discovery response.",
            )
        try:
            result = self._post(conn, path, data=data)
        except errors.ResourceError as exc:
            if exc.status_code == 400:
                raise errors.AccountError(self._REJECTED_MSG) from exc
            raise
        token = result.get("access_token")
        if not token:
            raise errors.AccountError("No access token received")
        return token

    def authenticate(self, conn: types.ConnectionP) -> httpx2.Client:
        self.access_token = self._get_access_token(conn)
        self._apply_token(conn, self.access_token)
        return conn.session

    def login(self, conn: types.ConnectionP) -> None:
        conn.session = self.authenticate(conn)

    def logoff(self, conn: types.ConnectionP) -> None:
        if self.access_token:
            self.access_token = None
            self._apply_token(conn, None)


class _RefreshTokenAuthenticator(Authenticator):
    """Base for logins that are renewed with a refresh token.

    Subclasses differ in how they get the first tokens.
    """

    client_id: str
    client_secret: str
    verify: bool
    access_token: str | None
    refresh_token: str | None
    token_endpoint: str | None

    def _verify_tls(self, conn: types.ConnectionP) -> bool:
        """TLS setting for requests that do not run through the connection's session.

        ``verify`` is not part of the credential bundle, so an authenticator rebuilt
        from a store only knows the default. The connection has the caller's setting.
        """
        return self.verify and conn.verify_certificate

    def _is_own_login(self, bundle: dict[str, Any]) -> bool:
        """Whether ``bundle`` has complete tokens of this method and client."""
        return bool(
            bundle.get("method") == self.METHOD
            and bundle.get("client_id") == self.client_id
            and bundle.get("access_token")
            and bundle.get("refresh_token"),
        )

    def authenticate(self, conn: types.ConnectionP) -> httpx2.Client:
        """Refresh the access token and apply it to the session.

        The refresh token changes too if the server rotates it. The full bundle
        goes to ``on_token_refresh``, so that what a consumer saves is enough to
        continue the login in the next process.
        """
        if not self.refresh_token or not self.token_endpoint:
            raise errors.RenewalNotPossibleError(
                f"{type(self).__name__} cannot refresh: "
                "no refresh_token or token_endpoint stored",
            )
        data: dict[str, Any] = {
            "grant_type": "refresh_token",
            "refresh_token": self.refresh_token,
            "client_id": self.client_id,
        }
        if self.client_secret:
            data["client_secret"] = self.client_secret
        with errors.translate_transport_errors(self.token_endpoint):
            resp = httpx2.post(
                self.token_endpoint,
                data=data,
                timeout=15,
                verify=self._verify_tls(conn),
            )
        try:
            resp.raise_for_status()
        except httpx2.HTTPStatusError as exc:
            if exc.response.status_code == 400:
                raise errors.AccountError(
                    "Refresh token expired or revoked — re-authentication required",
                ) from exc
            raise errors.TokenRequestError(exc) from exc
        tokens = resp.json()
        token = tokens.get("access_token")
        if not token:
            raise errors.AccountError("No access token in refresh response")
        self.access_token = token
        if "refresh_token" in tokens:
            self.refresh_token = tokens["refresh_token"]
        self._apply_token(conn, token)
        if self.on_token_refresh:
            self.on_token_refresh(self.to_bundle())
        return conn.session

    def logoff(self, conn: types.ConnectionP) -> None:
        self._apply_token(conn, None)

    def to_bundle(self) -> dict[str, Any]:
        bundle: dict[str, Any] = {
            "method": self.METHOD,
            "client_id": self.client_id,
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "token_endpoint": self.token_endpoint,
        }
        if self.client_secret:
            bundle["client_secret"] = self.client_secret
        return bundle


# --- Password Grant (RFC 6749 §4.3) ---------------------------------------


class PasswordGrantAuthenticator(_GrantAuthenticator):
    """RFC 6749 §4.3 — Resource Owner Password Credentials Grant.

    The classic "log in with username + password" flow. Persistence shape:
    ``{"method": "password", "username": ..., "password": ..., "organization": ...}``.
    """

    METHOD = "password"
    _REJECTED_MSG = "Login failed: invalid username or password"

    def __init__(
        self,
        username: str | None,
        password: str | None,
        organization: str | None = None,
    ):
        self.username = username
        self.password = password
        self.organization = organization

    @property
    def token(self) -> str | None:
        """The current access token."""
        return self.access_token

    @token.setter
    def token(self, value: str | None) -> None:
        self.access_token = value

    def _grant_data(self) -> dict[str, Any]:
        return {
            "grant_type": "password",
            "username": self.username,
            "password": self.password,
            "client_id": "docuware.platform.net.client",
            "scope": "docuware.platform",
        }

    def to_bundle(self) -> dict[str, Any]:
        bundle: dict[str, Any] = {
            "method": self.METHOD,
            "username": self.username,
            "password": self.password,
        }
        if self.organization:
            bundle["organization"] = self.organization
        return bundle

    @classmethod
    def from_bundle(cls, bundle: dict[str, Any]) -> PasswordGrantAuthenticator:
        return cls(
            username=bundle.get("username"),
            password=bundle.get("password"),
            organization=bundle.get("organization"),
        )


class OAuth2Authenticator(PasswordGrantAuthenticator):
    """Deprecated alias for :class:`PasswordGrantAuthenticator`.

    The name "OAuth2Authenticator" was misleading — all four authenticators
    are OAuth2. The Password Grant flow specifically is now called
    ``PasswordGrantAuthenticator``.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        warnings.warn(
            "OAuth2Authenticator is deprecated, use PasswordGrantAuthenticator",
            DeprecationWarning,
            stacklevel=2,
        )
        super().__init__(*args, **kwargs)


# --- Client Credentials (RFC 6749 §4.4) -----------------------------------


class ClientCredentialsAuthenticator(_GrantAuthenticator):
    """RFC 6749 §4.4 — Client Credentials Grant.

    Service-to-service authentication: no user, no browser. The application
    authenticates itself via ``client_id`` + ``client_secret``. Suited for
    backend jobs, ETL pipelines, scheduled tasks, MCP servers — anywhere a
    *machine* talks to DocuWare, not a person on behalf of a machine.

    No refresh_token (RFC §4.4.3: "SHOULD NOT be included"). On 401/403 the
    library re-requests a fresh access_token from the stored client_secret;
    that re-acquisition is the substitute for refresh.

    ``verify`` is accepted for signature symmetry with the other
    authenticators but has no effect here: all requests run through the
    Connection's session, which already carries the TLS settings from
    ``verify_certificate``.
    """

    METHOD = "client_credentials"
    _REJECTED_MSG = "Client credentials login failed: invalid client_id or client_secret"

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        scope: str = "docuware.platform",
        verify: bool = True,
    ):
        self.client_id = client_id
        self.client_secret = client_secret
        self.scope = scope
        self.verify = verify

    def _grant_data(self) -> dict[str, Any]:
        return {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "scope": self.scope,
        }

    def to_bundle(self) -> dict[str, Any]:
        return {
            "method": self.METHOD,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "scope": self.scope,
        }

    @classmethod
    def from_bundle(cls, bundle: dict[str, Any]) -> ClientCredentialsAuthenticator:
        return cls(
            client_id=bundle["client_id"],
            client_secret=bundle["client_secret"],
            scope=bundle.get("scope", "docuware.platform"),
        )


# --- Authorization Code + PKCE (RFC 6749 §4.1 + RFC 7636) -----------------


class PkceAuthenticator(_RefreshTokenAuthenticator):
    """RFC 6749 §4.1 + RFC 7636 — Authorization Code Grant with PKCE.

    Self-contained: starts a local callback HTTP server, opens the browser,
    handles state validation, performs the code exchange, refreshes access
    tokens on demand, and rotates persisted bundles via ``on_token_refresh``.

    For public clients (native apps), leave ``client_secret=None``. For
    confidential clients (web apps with a registered secret), set it.

    First call to :meth:`login` runs the PKCE flow if no stored tokens are
    present; subsequent calls reuse the stored tokens. On 401/403 the library
    calls :meth:`authenticate`, which performs the refresh_token grant.
    """

    METHOD = "pkce"
    _CAN_LOG_IN_AGAIN = True

    def __init__(
        self,
        client_id: str,
        client_secret: str | None = None,
        *,
        redirect_port: int = 0,
        redirect_host: str = "127.0.0.1",
        callback_path: str = "/callback",
        callback_timeout: float = 120.0,
        on_browser_open: Callable[[str], None] | None = None,
        verify: bool = True,
        access_token: str | None = None,
        refresh_token: str | None = None,
        token_endpoint: str | None = None,
        on_token_refresh: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.client_id = client_id
        self.client_secret = client_secret or ""
        self.redirect_port = redirect_port
        self.redirect_host = redirect_host
        self.callback_path = callback_path
        self.callback_timeout = callback_timeout
        self.on_browser_open = on_browser_open
        self.verify = verify
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.token_endpoint = token_endpoint
        self.on_token_refresh = on_token_refresh

    def login(self, conn: types.ConnectionP) -> None:
        if not (self.access_token and self.refresh_token):
            self._run_pkce_flow(conn)
        self._apply_token(conn, self.access_token)

    def _run_pkce_flow(self, conn: types.ConnectionP) -> None:
        verify = self._verify_tls(conn)
        endpoints = oauth.discover_oauth_endpoints(conn.base_url, verify=verify)
        self.token_endpoint = endpoints.token_endpoint

        callback_path_local = self.callback_path
        received = threading.Event()

        class _Handler(http.server.BaseHTTPRequestHandler):
            timeout = 10
            code: str | None = None
            state: str | None = None
            error: str | None = None

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != callback_path_local:
                    self.send_response(404)
                    self.end_headers()
                    return
                params = urllib.parse.parse_qs(parsed.query)
                cls = type(self)
                cls.code = params.get("code", [None])[0]
                cls.state = params.get("state", [None])[0]
                cls.error = params.get("error", [None])[0]
                outcome = "complete" if cls.code else "failed"
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(
                        f"<h1>Login {outcome}. You may close this window.</h1>".encode(),
                    )
                finally:
                    if cls.code or cls.error:
                        received.set()

            def log_message(self, format: str, *args: object) -> None:
                pass

        # Bind directly (port 0 = ephemeral) and read the actual port from the
        # bound socket — probing for a free port beforehand would be racy.
        # One thread per connection: browsers open connections in advance without
        # sending a request, and those must not block the callback or the timeout.
        server = http.server.ThreadingHTTPServer(
            (self.redirect_host, self.redirect_port),
            _Handler,
        )
        threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.1},
            daemon=True,
        ).start()
        try:
            port = server.server_address[1]
            redirect_uri = f"http://{self.redirect_host}:{port}{self.callback_path}"
            verifier, challenge = oauth.generate_pkce()
            state = secrets.token_urlsafe(32)
            auth_url = oauth.build_authorization_url(
                endpoints.authorization_endpoint,
                self.client_id,
                redirect_uri,
                challenge,
                state,
            )
            opener = self.on_browser_open or webbrowser.open
            opener(auth_url)

            if not received.wait(self.callback_timeout):
                raise errors.AccountError(
                    f"PKCE login timed out after {self.callback_timeout}s — no callback received",
                )
        finally:
            server.shutdown()
            server.server_close()

        if _Handler.error:
            raise errors.AccountError(f"PKCE login failed: {_Handler.error}")
        if _Handler.state != state:
            raise errors.AccountError("PKCE state mismatch — possible CSRF, aborted")
        if not _Handler.code:
            raise errors.AccountError("PKCE callback returned no authorization code")

        tokens = oauth.exchange_pkce_code(
            code=_Handler.code,
            code_verifier=verifier,
            redirect_uri=redirect_uri,
            token_endpoint=self.token_endpoint,
            client_id=self.client_id,
            client_secret=self.client_secret,
            verify=verify,
        )
        self.access_token = tokens.get("access_token")
        self.refresh_token = tokens.get("refresh_token")
        if not self.access_token:
            raise errors.AccountError("No access token in PKCE exchange response")
        if self.on_token_refresh:
            self.on_token_refresh(self.to_bundle())

    def _resume(self, bundle: dict[str, Any]) -> bool:
        if self.access_token or self.refresh_token or not self._is_own_login(bundle):
            return False
        self.access_token = bundle["access_token"]
        self.refresh_token = bundle["refresh_token"]
        self.token_endpoint = bundle.get("token_endpoint")
        return True

    def logoff(self, conn: types.ConnectionP) -> None:
        # DocuWare's IdentityServer has no standard revocation endpoint;
        # we discard tokens locally.
        self.access_token = None
        self.refresh_token = None
        super().logoff(conn)

    @classmethod
    def from_bundle(cls, bundle: dict[str, Any]) -> PkceAuthenticator:
        return cls(
            client_id=bundle["client_id"],
            client_secret=bundle.get("client_secret"),
            access_token=bundle.get("access_token"),
            refresh_token=bundle.get("refresh_token"),
            token_endpoint=bundle.get("token_endpoint"),
        )


# --- Bring-your-own-Token (no flow at all) --------------------------------


def _token_hash(token: str | None) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


class TokenAuthenticator(_RefreshTokenAuthenticator):
    """Bring-your-own OAuth2 tokens — no browser, no discovery.

    For applications that handle OAuth2 entirely outside this library (e.g.
    web servers with their own auth stack, externally injected tokens).
    The client refreshes automatically on 401/403 via the supplied
    refresh_token.

    An application may pass the same initial tokens on every start. With a
    credential store, :func:`docuware.connect` then continues with the stored
    tokens that were refreshed from them. Other tokens replace the stored ones.

    Args:
        access_token:     Initial OAuth2 access token.
        refresh_token:    OAuth2 refresh token used to obtain new access tokens.
        token_endpoint:   Full URL of the OAuth2 token endpoint.
        client_id:        OAuth2 client ID (public client / native app).
        client_secret:    OAuth2 client secret — required for confidential clients
                          (web apps), empty for public/native clients.
        verify:           Whether to verify TLS certificates on the refresh request.
        on_token_refresh: Optional callback invoked after a successful refresh
                          with the credential bundle (see :meth:`to_bundle`).
                          Use it to persist tokens.
    """

    METHOD = "token"

    def __init__(
        self,
        access_token: str,
        refresh_token: str,
        token_endpoint: str,
        client_id: str,
        client_secret: str = "",
        verify: bool = True,
        on_token_refresh: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.token_endpoint = token_endpoint
        self.client_id = client_id
        self.client_secret = client_secret
        self.verify = verify
        self.on_token_refresh = on_token_refresh
        self._initial_token_hash = _token_hash(refresh_token)

    def _resume(self, bundle: dict[str, Any]) -> bool:
        if not self._is_own_login(bundle):
            return False
        # Without this check the stored tokens of one user would win over the
        # tokens of another user that the caller passes.
        initial = bundle.get("initial_token_hash") or _token_hash(bundle["refresh_token"])
        if self._initial_token_hash not in (
            initial,
            _token_hash(bundle["refresh_token"]),
        ):
            return False
        self.access_token = bundle["access_token"]
        self.refresh_token = bundle["refresh_token"]
        self._initial_token_hash = initial
        return True

    def login(self, conn: types.ConnectionP) -> None:
        self._apply_token(conn, self.access_token)

    def to_bundle(self) -> dict[str, Any]:
        bundle = super().to_bundle()
        if self._initial_token_hash != _token_hash(self.refresh_token):
            bundle["initial_token_hash"] = self._initial_token_hash
        return bundle

    @classmethod
    def from_bundle(cls, bundle: dict[str, Any]) -> TokenAuthenticator:
        auth = cls(
            access_token=bundle["access_token"],
            refresh_token=bundle["refresh_token"],
            token_endpoint=bundle["token_endpoint"],
            client_id=bundle["client_id"],
            client_secret=bundle.get("client_secret", ""),
        )
        auth._initial_token_hash = (
            bundle.get("initial_token_hash") or auth._initial_token_hash
        )
        return auth


_BY_METHOD: dict[str, type[Authenticator]] = {
    cls.METHOD: cls
    for cls in (
        PasswordGrantAuthenticator,
        ClientCredentialsAuthenticator,
        PkceAuthenticator,
        TokenAuthenticator,
    )
}


def authenticator_from_bundle(bundle: dict[str, Any]) -> Authenticator:
    """Rebuild the authenticator that wrote ``bundle``, see :meth:`Authenticator.to_bundle`.

    Bundles without ``method`` are from versions that only had the password login.
    """
    method = bundle.get("method") or PasswordGrantAuthenticator.METHOD
    cls = _BY_METHOD.get(method)
    if cls is None:
        raise errors.AccountError(f"Unknown auth method in credential bundle: {method!r}")
    return cls.from_bundle(bundle)
