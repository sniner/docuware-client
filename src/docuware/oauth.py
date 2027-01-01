"""OAuth2 utilities for DocuWare PKCE flows.

Provides building blocks that any application can use to implement
an Authorization Code + PKCE login flow against DocuWare:

    endpoints = discover_oauth_endpoints(url)
    verifier, challenge = generate_pkce()
    auth_url = build_authorization_url(
        endpoints.authorization_endpoint, client_id,
        redirect_uri, challenge, state,
    )
    # ... user logs in via browser, callback returns code ...
    tokens = exchange_pkce_code(code, verifier, redirect_uri,
                                endpoints.token_endpoint, client_id)

The interactive parts (opening a browser, running a local callback server,
prompting the user) are intentionally left to the application layer.
See the examples/oauth2_login.py script for a complete reference implementation.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import urllib.parse
from collections.abc import Callable
from typing import Any, NamedTuple

import httpx2

from docuware import errors

# OAuth scopes requested from DocuWare's Identity Service.
#
#   docuware.platform  — access to the DocuWare Platform REST API
#   openid             — OpenID Connect; provides the "sub" claim (user ID)
#   dwprofile          — DocuWare-specific profile claims (display name,
#                        e-mail, organization membership)
#   offline_access     — issues a refresh token so the session can be
#                        renewed without re-prompting the user
DW_OAUTH_SCOPES = "docuware.platform openid dwprofile offline_access"

__all__ = [
    "DW_OAUTH_SCOPES",
    "OAuthEndpoints",
    "build_authorization_url",
    "discover_oauth_endpoints",
    "exchange_pkce_code",
    "generate_pkce",
    "normalize_docuware_url",
]


class OAuthEndpoints(NamedTuple):
    """Result of OAuth2 endpoint discovery."""

    authorization_endpoint: str
    token_endpoint: str
    identity_service_url: str


def generate_pkce() -> tuple[str, str]:
    """Generate a PKCE code_verifier and code_challenge (S256).

    Returns:
        A ``(code_verifier, code_challenge)`` tuple.  The verifier is a
        128-character URL-safe random string; the challenge is its SHA-256
        hash, base64url-encoded without padding.
    """
    verifier = secrets.token_urlsafe(96)[:128]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorization_url(
    authorization_endpoint: str,
    client_id: str,
    redirect_uri: str,
    code_challenge: str,
    state: str,
    *,
    scope: str = DW_OAUTH_SCOPES,
) -> str:
    """Build the OAuth2 authorization URL with PKCE parameters.

    Args:
        authorization_endpoint: The authorization endpoint URL
            (from :func:`discover_oauth_endpoints`).
        client_id:      OAuth2 client ID from the DocuWare App Registration.
        redirect_uri:   Redirect URI registered in the App Registration.
        code_challenge: PKCE code challenge (from :func:`generate_pkce`).
        state:          Anti-CSRF state parameter.
        scope:          OAuth2 scopes to request.  Defaults to
                        :data:`DW_OAUTH_SCOPES`.

    Returns:
        The full authorization URL to redirect the user to.
    """
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "state": state,
    }
    return f"{authorization_endpoint}?{urllib.parse.urlencode(params)}"


def normalize_docuware_url(value: str) -> str:
    """Expand a bare hostname or short tenant name to a full DocuWare Platform URL.

    A hostname without dots and without a port is assumed to be a DocuWare Cloud
    tenant name and ``.docuware.cloud`` is appended automatically; ``localhost``
    is left alone. An existing ``/DocuWare`` path is recognised in any case.

    Examples::

        normalize_docuware_url("acme")
        # → "https://acme.docuware.cloud/DocuWare/Platform"

        normalize_docuware_url("dw.example.com")
        # → "https://dw.example.com/DocuWare/Platform"

        normalize_docuware_url("https://dw.example.com/DocuWare/Platform")
        # → "https://dw.example.com/DocuWare/Platform"  (unchanged)

        normalize_docuware_url("localhost:8080")
        # → "https://localhost:8080/DocuWare/Platform"
    """
    v = value.strip()
    if not v:
        return v
    if "://" not in v:
        host, slash, rest = v.partition("/")
        if "." not in host and ":" not in host and host.casefold() != "localhost":
            host += ".docuware.cloud"
        v = f"https://{host}{slash}{rest}"
    parts = urllib.parse.urlsplit(v)
    path = parts.path.rstrip("/")
    if "/docuware/" in path.casefold():
        return v
    path += "/Platform" if path.casefold().endswith("/docuware") else "/DocuWare/Platform"
    return urllib.parse.urlunsplit(parts._replace(path=path))


def _discover_oidc(
    docuware_url: str,
    *,
    verify: bool = True,
    fetch_json: Callable[[str], Any] | None = None,
) -> tuple[str, Any]:
    """Run the two-step discovery chain and return ``(identity_url, oidc_config)``.

    ``fetch_json`` GETs a URL and returns the parsed JSON body; the default is
    a plain ``httpx2.get`` honouring ``verify``. Callers can inject a
    session-bound getter to reuse an existing connection's TLS settings.
    All failures are translated to :class:`errors.OAuthDiscoveryError`.
    """
    if fetch_json is None:

        def _default_fetch(url: str) -> Any:
            resp = httpx2.get(
                url,
                headers={"Accept": "application/json"},
                timeout=10,
                follow_redirects=True,
                verify=verify,
            )
            resp.raise_for_status()
            return resp.json()

        fetch_json = _default_fetch

    platform_url = normalize_docuware_url(docuware_url)
    info_url = platform_url.rstrip("/") + "/Home/IdentityServiceInfo"
    try:
        info = fetch_json(info_url)
    except Exception as exc:
        raise errors.OAuthDiscoveryError(
            f"DocuWare not reachable ({info_url}): {exc}",
        ) from exc

    try:
        identity_url = (info.get("IdentityServiceUrl") or "").strip()
    except Exception as exc:
        raise errors.OAuthDiscoveryError(
            f"Could not parse IdentityServiceInfo: {exc}",
        ) from exc

    if not identity_url:
        raise errors.OAuthDiscoveryError(
            "IdentityServiceUrl missing in DocuWare response.",
        )

    discovery_url = identity_url.rstrip("/") + "/.well-known/openid-configuration"
    try:
        oidc = fetch_json(discovery_url)
    except Exception as exc:
        raise errors.OAuthDiscoveryError(
            f"OpenID Connect discovery failed ({discovery_url}): {exc}",
        ) from exc

    return identity_url, oidc


def discover_oauth_endpoints(
    docuware_url: str,
    *,
    verify: bool = True,
    fetch_json: Callable[[str], Any] | None = None,
) -> OAuthEndpoints:
    """Discover the OAuth2 authorization and token endpoints for a DocuWare instance.

    Works for both DocuWare Cloud (where the Identity Service lives on a
    separate host like ``login-emea.docuware.cloud``) and Self-Hosted
    instances (where identity is on the same host).

    Performs two HTTP requests:
      1. ``GET <docuware_url>/Home/IdentityServiceInfo`` — DocuWare-specific endpoint
         that returns the Identity Service base URL (requested as JSON).
      2. ``GET <identity_url>/.well-known/openid-configuration`` — standard OpenID
         Connect discovery document.

    Args:
        docuware_url: DocuWare server URL.  Accepts any of:

                      - Full Platform URL: ``https://acme.docuware.cloud/DocuWare/Platform``
                      - Base server URL: ``https://acme.docuware.cloud``
                      - Bare hostname: ``acme.docuware.cloud``
                      - Short tenant name: ``acme`` (expands to ``acme.docuware.cloud``)
        verify:       Whether to verify TLS certificates (default ``True``).
                      Set to ``False`` for on-prem instances with self-signed certs.
        fetch_json:   Optional callable that GETs a URL and returns the parsed
                      JSON body.  Defaults to a plain ``httpx2.get`` honouring
                      ``verify``; inject a session-bound getter to reuse an
                      existing connection.

    Returns:
        An :class:`OAuthEndpoints` named tuple with ``authorization_endpoint``,
        ``token_endpoint``, and ``identity_service_url``.

    Raises:
        errors.OAuthDiscoveryError: If either request fails or the expected
            fields are absent.  Subclasses RuntimeError for backwards
            compatibility.
    """
    identity_url, oidc = _discover_oidc(
        docuware_url,
        verify=verify,
        fetch_json=fetch_json,
    )

    auth_ep = oidc.get("authorization_endpoint", "")
    token_ep = oidc.get("token_endpoint", "")
    if not auth_ep or not token_ep:
        raise errors.OAuthDiscoveryError(
            "Endpoints missing in OpenID Connect discovery response.",
        )

    return OAuthEndpoints(auth_ep, token_ep, identity_url)


def exchange_pkce_code(
    code: str,
    code_verifier: str,
    redirect_uri: str,
    token_endpoint: str,
    client_id: str,
    *,
    client_secret: str = "",
    verify: bool = True,
) -> dict[str, Any]:
    """Exchange an OAuth2 authorization code for tokens.

    Sends a ``grant_type=authorization_code`` POST to the token endpoint and
    returns the raw token response as a dict (contains ``access_token``,
    ``refresh_token``, ``expires_in``, etc.).

    Supports both public clients (native/SPA apps using PKCE) and confidential
    clients (web apps with a ``client_secret``).

    Args:
        code:           Authorization code received in the callback.
        code_verifier:  PKCE code verifier string (plain text, not hashed).
        redirect_uri:   Redirect URI used in the authorization request — must
                        match the value registered in the DocuWare App Registration
                        exactly, including the port number.
        token_endpoint: Token endpoint URL (from :func:`discover_oauth_endpoints`).
        client_id:      OAuth2 client ID from the DocuWare App Registration.
        client_secret:  OAuth2 client secret — required for confidential clients
                        (web apps), empty for public/native clients (default).
        verify:         Whether to verify TLS certificates (default ``True``).

    Returns:
        Token response dict with at least ``access_token`` and ``refresh_token``.

    Raises:
        errors.AccountError: If the token endpoint returns HTTP 400 (invalid/expired code).
        errors.TokenRequestError: If the token endpoint returns any other error response.
        errors.ConnectionFailedError: If the token endpoint does not answer.
    """
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": code_verifier,
    }
    if client_secret:
        data["client_secret"] = client_secret
    with errors.translate_transport_errors(token_endpoint):
        resp = httpx2.post(
            token_endpoint,
            data=data,
            timeout=15,
            verify=verify,
        )
    try:
        resp.raise_for_status()
    except httpx2.HTTPStatusError as exc:
        if exc.response.status_code == 400:
            raise errors.AccountError(
                "Authorization code exchange failed — code may be invalid or expired",
            ) from exc
        raise errors.TokenRequestError(exc) from exc
    return resp.json()
