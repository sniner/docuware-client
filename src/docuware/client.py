from __future__ import annotations

import logging
import os
import pathlib
import warnings
from collections.abc import Callable
from typing import Any, Literal, Self, overload

from docuware import auth, conn, errors, oauth, persistence, structs, types
from docuware.organization import Organization

log = logging.getLogger(__name__)


def _save_bundle(
    store: persistence.CredentialStore,
    bundle: dict[str, Any],
    existing: dict[str, Any],
) -> None:
    """Save bundle to store iff it differs from existing. OSError → warning."""
    if existing == bundle:
        return
    try:
        store.save(bundle)
    except OSError as exc:
        log.warning("Failed to save credentials: %s", exc)


def _same_server(stored_url: str | None, url: str) -> bool:
    """Whether stored tokens may be sent to ``url``. A missing stored URL counts as no."""
    if not stored_url:
        return False
    left, right = (
        oauth.normalize_docuware_url(u).rstrip("/").casefold() for u in (stored_url, url)
    )
    return left == right


class DocuwareClient:
    def __init__(
        self,
        url: str,
        verify_certificate: bool = True,
        timeout: float | None = None,
        authenticator: types.AuthenticatorP | None = None,
    ):
        self.conn = conn.Connection(
            oauth.normalize_docuware_url(url),
            case_insensitive=True,
            verify_certificate=verify_certificate,
            authenticator=authenticator,
            timeout=timeout,
        )
        self.endpoints: structs.Endpoints = structs.Endpoints({})
        self.resources: structs.Resources = structs.Resources({})
        self.version: str | None = None

    @property
    def organizations(self) -> list[Organization]:
        """The organizations the user has access to, requested on each access."""
        result = self.conn.get_json(self.endpoints["organizations"])
        return [Organization(org, self) for org in result.get("Organization", [])]

    @overload
    def organization(self, key: str, *, required: Literal[True]) -> Organization: ...

    @overload
    def organization(
        self,
        key: str,
        *,
        required: Literal[False] = False,
    ) -> Organization | None: ...

    def organization(self, key: str, *, required: bool = False) -> Organization | None:
        """Access organization by id or name."""
        return structs.first_item_by_id_or_name(
            self.organizations,
            key,
            required=required,
        )

    def login(
        self,
        username: str | None = None,
        password: str | None = None,
        organization: str | None = None,
    ) -> DocuwareClient:
        """Run the configured authenticator's login flow and init the platform.

        Use this when you've built the authenticator yourself (custom refresh
        callback, custom browser opener, alternative :class:`Connection`) and
        want to drive the login step explicitly. :func:`connect` is the
        high-level wrapper that covers the common cases.

        If ``organization`` is given (here or to the authenticator), the login fails
        with :class:`AccountError` unless the user has access to it.

        Backwards-compat fallback: if no authenticator was passed to the
        constructor, the ``username`` / ``password`` / ``organization`` kwargs
        build a :class:`PasswordGrantAuthenticator` on the fly.
        """
        if not self.conn.authenticator:
            self.conn.authenticator = auth.PasswordGrantAuthenticator(
                username=username,
                password=password,
                organization=organization,
            )
        self.conn.authenticator.login(self.conn)
        self._init_platform()
        wanted = organization or getattr(self.conn.authenticator, "organization", None)
        if wanted:
            self._require_organization(wanted)
        return self

    def _require_organization(self, key: str) -> None:
        # The login request has no parameter for the organization, the server derives
        # it from the user. Without this check a wrong name would go unnoticed.
        available = self.organizations
        if structs.first_item_by_id_or_name(available, key, default=None) is None:
            names = ", ".join(repr(org.name) for org in available) or "none"
            raise errors.AccountError(
                f"Organization {key!r} is not available to this user (available: {names})",
            )

    def _init_platform(self) -> None:
        res = self.conn.get_json("/DocuWare/Platform")
        self.endpoints = structs.Endpoints(res)
        self.resources = structs.Resources(res)
        self.version = res.get("Version")

    def logoff(self) -> None:
        if self.conn.authenticator:
            self.conn.authenticator.logoff(self.conn)

    def close(self) -> None:
        self.logoff()
        self.conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _default_authenticator(
    stored: dict[str, Any],
    username: str | None,
    password: str | None,
    organization: str | None,
) -> auth.Authenticator:
    """Choose the login for :func:`connect` if the caller passes no authenticator.

    That is the stored one, unless the caller passes a user name or password:
    connecting as the stored user instead would go unnoticed.
    """
    stored_method = stored.get("method") or "password"
    if stored_method != "password" and not (username or password):
        return auth.authenticator_from_bundle(stored)
    return auth.PasswordGrantAuthenticator(
        username=username or os.environ.get("DW_USERNAME") or stored.get("username"),
        password=password or os.environ.get("DW_PASSWORD") or stored.get("password"),
        organization=(
            organization or os.environ.get("DW_ORG") or stored.get("organization")
        ),
    )


def _login(client: DocuwareClient, organization: str | None, may_retry: bool) -> None:
    """Log in, and once more from scratch if stored tokens are rejected."""
    try:
        client.login(organization=organization)
        if may_retry:
            # DocuWare serves the platform root to anyone, so login() succeeds
            # with expired tokens as well. The organizations need a valid one.
            client.conn.get(client.endpoints["organizations"])
    except errors.AccountError:
        if not may_retry:
            raise
        log.info("Stored tokens were rejected, starting a new login")
        client.logoff()
        client.login(organization=organization)


def connect(
    url: str | None = None,
    username: str | None = None,
    password: str | None = None,
    organization: str | None = None,
    *,
    authenticator: auth.Authenticator | None = None,
    credential_store: persistence.CredentialStore | None = None,
    credentials_file: str | pathlib.Path | None = None,
    verify_certificate: bool = True,
    timeout: float | None = None,
) -> DocuwareClient:
    """Connect to DocuWare using one of four supported auth flows.

    Resolution order:

    1. **Explicit ``authenticator=``** — used directly. URL is resolved from
       ``url`` arg, ``DW_URL`` env, or the ``url`` field of an existing store
       bundle. A :class:`PkceAuthenticator` without tokens continues the login
       stored for the same server and ``client_id``; the browser opens only if
       there is none or its tokens are no longer accepted. A
       :class:`TokenAuthenticator` continues with stored tokens that were
       refreshed from the ones it was created with. After login the
       resulting bundle is saved to ``credential_store`` (if given).
       Token-rotating authenticators are auto-wired so rotated tokens persist
       on every refresh.
    2. **Populated ``credential_store=``** (non-password method) — the
       authenticator is reconstructed via ``method`` discriminator, then
       login() proceeds as above. Skipped if ``username`` or ``password`` is
       passed; the store then receives those credentials after the login.
    3. **Legacy password flow** — ``url``/``username``/``password``/
       ``organization`` resolved via Arg > Env > Store. URL is required.
       After login, the ``.credentials``-style bundle is saved if changed.
       A password that only ``DW_PASSWORD`` supplies is not saved.

    Args:
        authenticator:    Optional pre-built :class:`Authenticator`. Wins over
                          store-based reconstruction. Use this for PKCE or
                          client_credentials first-time setup.
        credential_store: Optional :class:`CredentialStore` adapter for
                          loading initial state and persisting rotated tokens.
        credentials_file: Legacy shortcut — lifted internally to a
                          :class:`JsonFileCredentialStore` at that path.
                          Mutually exclusive with ``credential_store``.
        timeout:          Request timeout in seconds. Defaults to ``DW_TIMEOUT``
                          env var, or 30 s.
        organization:     Name or ID of the organization, or ``DW_ORG`` env. Raises
                          :class:`AccountError` if the user has no access to it.
    """
    if credentials_file is not None and credential_store is not None:
        raise ValueError("credentials_file and credential_store are mutually exclusive")
    if credentials_file is not None:
        credential_store = persistence.JsonFileCredentialStore(credentials_file)

    stored = (credential_store.load() if credential_store is not None else None) or {}
    resolved_url = url or os.environ.get("DW_URL") or stored.get("url")
    if not resolved_url:
        raise errors.AccountError(
            "URL is required (arg, env DW_URL, or 'url' in the credential store)",
        )

    may_retry = password_from_env = False
    if authenticator is None:
        authenticator = _default_authenticator(stored, username, password, organization)
        password_from_env = isinstance(
            authenticator,
            auth.PasswordGrantAuthenticator,
        ) and authenticator.password not in (password, stored.get("password"))
    elif _same_server(stored.get("url"), resolved_url) and authenticator._resume(stored):
        may_retry = authenticator._CAN_LOG_IN_AGAIN
    if credential_store is not None:
        authenticator.add_store(credential_store, url=resolved_url)

    client = DocuwareClient(
        resolved_url,
        verify_certificate=verify_certificate,
        timeout=timeout,
        authenticator=authenticator,
    )
    try:
        _login(client, organization or os.environ.get("DW_ORG"), may_retry)
    except BaseException:
        client.conn.close()
        raise

    if credential_store is not None and not password_from_env:
        _save_bundle(
            credential_store,
            {**authenticator.to_bundle(), "url": resolved_url},
            stored,
        )
    return client


def connect_with_tokens(
    url: str,
    access_token: str = "",
    refresh_token: str = "",
    token_endpoint: str = "",
    client_id: str = "",
    *,
    client_secret: str = "",
    token_store: persistence.CredentialStore | None = None,
    on_token_refresh: Callable[[dict[str, Any]], None] | None = None,
    verify_certificate: bool = True,
    timeout: float | None = None,
) -> DocuwareClient:
    """Connect to DocuWare using an existing OAuth2 access+refresh token pair.

    .. deprecated:: 0.8.0
       Prefer ``connect(authenticator=TokenAuthenticator(...), credential_store=...)``
       which works the same way and is consistent with the other auth flows.

    Intended for applications that handle the OAuth2 login flow themselves
    (e.g. PKCE in a non-localhost setting) and obtain tokens externally. The
    client refreshes automatically on 401/403 using the refresh token.

    DocuWare rotates refresh tokens (RFC 6749 §10.4) and revokes the entire
    token family on reuse. Production callers should pass a ``token_store``
    so rotated tokens are persisted across restarts.

    Args:
        token_store:      Optional :class:`CredentialStore`. If populated,
                          its tokens override the explicit args; if empty,
                          the explicit args bootstrap it. Mutually exclusive
                          with ``on_token_refresh``.
        on_token_refresh: Mutually exclusive with ``token_store``.
    """
    warnings.warn(
        "connect_with_tokens is deprecated, use "
        "connect(authenticator=TokenAuthenticator(...), credential_store=...)",
        DeprecationWarning,
        stacklevel=2,
    )
    if token_store is not None and on_token_refresh is not None:
        raise ValueError(
            "token_store and on_token_refresh are mutually exclusive — "
            "the store's save() is used as the refresh callback",
        )

    if token_store is not None:
        bundle = token_store.load()
        if bundle:
            stored_access = bundle.get("access_token", "")
            stored_refresh = bundle.get("refresh_token", "")
            if not (stored_access and stored_refresh):
                raise errors.AccountError(
                    "token_store returned an incomplete bundle "
                    "(missing access_token or refresh_token)",
                )
            if (access_token and access_token != stored_access) or (
                refresh_token and refresh_token != stored_refresh
            ):
                log.info(
                    "token_store contains tokens; ignoring explicit access_token/refresh_token",
                )
            access_token = stored_access
            refresh_token = stored_refresh
            # Recover static config from the bundle when the caller omitted it.
            token_endpoint = token_endpoint or bundle.get("token_endpoint", "")
            client_id = client_id or bundle.get("client_id", "")
            client_secret = client_secret or bundle.get("client_secret", "")
        elif not (access_token and refresh_token):
            raise errors.AccountError(
                "token_store is empty and no explicit access_token/refresh_token "
                "given — run the PKCE login first to seed the store",
            )

    if not access_token or not refresh_token:
        raise errors.AccountError(
            "access_token and refresh_token are required "
            "(or supply a populated token_store)",
        )
    if not token_endpoint or not client_id:
        raise errors.AccountError("token_endpoint and client_id are required")

    authenticator = auth.TokenAuthenticator(
        access_token=access_token,
        refresh_token=refresh_token,
        token_endpoint=token_endpoint,
        client_id=client_id,
        client_secret=client_secret,
        verify=verify_certificate,
        on_token_refresh=on_token_refresh,
    )
    return connect(
        url=url,
        authenticator=authenticator,
        credential_store=token_store,
        verify_certificate=verify_certificate,
        timeout=timeout,
    )
