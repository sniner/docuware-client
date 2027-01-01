"""connect() called the way the README and docs/oauth2-setup.md show it."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from unittest.mock import patch

import httpx
import pytest

from docuware import (
    ClientCredentialsAuthenticator,
    CredentialStore,
    DocuwareClient,
    PasswordGrantAuthenticator,
    PkceAuthenticator,
    TokenAuthenticator,
    connect,
    errors,
)

HOST = "acme.docuware.cloud"
TOKEN_ENDPOINT = f"https://{HOST}/DocuWare/Identity/connect/token"


class MemoryStore(CredentialStore):
    def __init__(self, bundle: Optional[Dict[str, Any]] = None):
        self.bundle = bundle
        self.saves: List[Dict[str, Any]] = []

    def load(self) -> Optional[Dict[str, Any]]:
        return self.bundle

    def save(self, bundle: Dict[str, Any]) -> None:
        self.bundle = dict(bundle)
        self.saves.append(self.bundle)


class Server:
    """DocuWare stand-in: one valid access token, one valid refresh token.

    Like the real server it answers the platform root without checking the token.
    """

    def __init__(self, access_token: str = "AT1", refresh_token: str = "RT1"):
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.refresh_verify: List[bool] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == HOST
        path = request.url.path
        if path.endswith("/IdentityServiceInfo"):
            identity = f"https://{HOST}/DocuWare/Identity"
            return httpx.Response(200, json={"IdentityServiceUrl": identity})
        if path.endswith("/openid-configuration"):
            return httpx.Response(200, json={"token_endpoint": TOKEN_ENDPOINT})
        if path.endswith("/connect/token"):
            return httpx.Response(200, json={"access_token": self.access_token})
        if path == "/DocuWare/Platform":
            links = [{"rel": "organizations", "href": "/DocuWare/Platform/Organizations"}]
            return httpx.Response(
                200,
                json={"Version": "7.11", "Links": links, "Resources": []},
            )
        if request.headers.get("Authorization") != f"Bearer {self.access_token}":
            return httpx.Response(401)
        return httpx.Response(200, json={"Organization": [{"Id": "1", "Name": "Acme"}]})

    def refresh(
        self,
        url: str,
        *,
        data: Dict[str, Any],
        verify: bool,
        **_: Any,
    ) -> httpx.Response:
        self.refresh_verify.append(verify)
        request = httpx.Request("POST", url)
        if data["refresh_token"] != self.refresh_token:
            return httpx.Response(400, json={"error": "invalid_grant"}, request=request)
        self.access_token += "+"
        self.refresh_token += "+"
        tokens = {"access_token": self.access_token, "refresh_token": self.refresh_token}
        return httpx.Response(200, json=tokens, request=request)


@pytest.fixture
def server(monkeypatch):
    for name in ("DW_URL", "DW_USERNAME", "DW_PASSWORD", "DW_ORG"):
        monkeypatch.delenv(name, raising=False)
    srv = Server()
    original = DocuwareClient.__init__

    def init(self: DocuwareClient, *args: Any, **kwargs: Any) -> None:
        original(self, *args, **kwargs)
        self.conn.session = httpx.Client(transport=httpx.MockTransport(srv.handle))

    monkeypatch.setattr(DocuwareClient, "__init__", init)
    monkeypatch.setattr("docuware.auth.httpx.post", srv.refresh)
    return srv


def _org_names(client: DocuwareClient) -> List[str]:
    return [org.name for org in client.organizations]


def _pkce_bundle(**changes: Any) -> Dict[str, Any]:
    bundle = {
        "method": "pkce",
        "url": HOST,
        "client_id": "cid",
        "access_token": "AT1",
        "refresh_token": "RT1",
        "token_endpoint": TOKEN_ENDPOINT,
    }
    return {**bundle, **changes}


def _browser_login(auth: PkceAuthenticator, server: Server):
    """Replace the browser part of the PKCE login with a successful result."""

    def login(conn: Any) -> None:
        auth.access_token = server.access_token
        auth.refresh_token = server.refresh_token
        auth.token_endpoint = TOKEN_ENDPOINT

    return patch.object(auth, "_run_pkce_flow", side_effect=login)


# --- URL without scheme ---


@pytest.mark.parametrize(
    "url",
    [HOST, "acme", f"https://{HOST}", f"https://{HOST}/DocuWare"],
)
def test_url_forms_password(server, url):
    assert _org_names(connect(url=url, username="u", password="p")) == ["Acme"]


def test_url_without_scheme_client_credentials(server):
    store = MemoryStore()
    auth = ClientCredentialsAuthenticator(client_id="cid", client_secret="sec")
    client = connect(url=HOST, authenticator=auth, credential_store=store)
    assert _org_names(client) == ["Acme"]
    assert store.bundle is not None
    assert store.bundle["url"] == HOST
    assert _org_names(connect(credential_store=store)) == ["Acme"]


# --- PKCE: the browser opens once, later calls use the stored tokens ---


def test_pkce_first_call_logs_in_second_call_reuses_tokens(server):
    store = MemoryStore()
    browser_logins = []
    for _ in range(2):
        auth = PkceAuthenticator(client_id="cid")
        with _browser_login(auth, server) as flow:
            client = connect(url=HOST, authenticator=auth, credential_store=store)
        assert _org_names(client) == ["Acme"]
        browser_logins.append(flow.call_count)
    assert browser_logins == [1, 0]


def test_pkce_refreshes_stored_tokens_without_browser(server):
    store = MemoryStore(_pkce_bundle(access_token="expired"))
    auth = PkceAuthenticator(client_id="cid")
    with _browser_login(auth, server) as flow:
        connect(url=HOST, authenticator=auth, credential_store=store)
    flow.assert_not_called()
    assert store.bundle == _pkce_bundle(access_token="AT1+", refresh_token="RT1+")


def test_pkce_rejected_tokens_fall_back_to_browser(server):
    store = MemoryStore(_pkce_bundle(access_token="expired", refresh_token="revoked"))
    auth = PkceAuthenticator(client_id="cid")
    with _browser_login(auth, server) as flow:
        connect(url=HOST, authenticator=auth, credential_store=store)
    flow.assert_called_once()
    assert store.bundle == _pkce_bundle()


@pytest.mark.parametrize(
    "stored",
    [
        {"client_id": "other"},
        {"method": "token"},
        {"url": "other.docuware.cloud"},
        {"url": None},
        {"refresh_token": None},
    ],
)
def test_pkce_ignores_tokens_of_another_login(server, stored):
    auth = PkceAuthenticator(client_id="cid")
    with _browser_login(auth, server) as flow:
        connect(
            url=HOST,
            authenticator=auth,
            credential_store=MemoryStore(_pkce_bundle(**stored)),
        )
    flow.assert_called_once()


def test_pkce_explicit_tokens_win_over_store(server):
    auth = PkceAuthenticator("cid", access_token="AT1", refresh_token="mine")
    store = MemoryStore(_pkce_bundle(access_token="stored"))
    connect(url=HOST, authenticator=auth, credential_store=store)
    assert auth.refresh_token == "mine"


def test_pkce_rebuilt_from_store_never_opens_browser(server):
    # Without authenticator= the caller may be a service with nobody at the screen.
    store = MemoryStore(_pkce_bundle(access_token="expired", refresh_token="revoked"))
    with patch.object(PkceAuthenticator, "_run_pkce_flow") as flow:
        client = connect(credential_store=store)
        with pytest.raises(errors.AccountError, match="expired or revoked"):
            _org_names(client)
    flow.assert_not_called()


# --- token refresh ---


@pytest.mark.parametrize("verify", [True, False])
def test_refresh_uses_certificate_setting_of_connect(server, verify):
    store = MemoryStore(_pkce_bundle(access_token="expired"))
    _org_names(connect(credential_store=store, verify_certificate=verify))
    assert server.refresh_verify == [verify]


def test_refresh_saves_and_calls_user_callback(server):
    store = MemoryStore()
    calls = []

    def callback(bundle: Dict[str, Any]) -> None:
        assert store.bundle is not None
        calls.append((bundle["refresh_token"], store.bundle["refresh_token"]))

    auth = TokenAuthenticator(
        "expired",
        "RT1",
        TOKEN_ENDPOINT,
        "cid",
        on_token_refresh=callback,
    )
    _org_names(connect(url=HOST, authenticator=auth, credential_store=store))
    # the store is already up to date when the callback runs
    assert calls == [("RT1+", "RT1+")]
    assert store.bundle is not None
    assert store.bundle["url"] == HOST


def test_add_store_twice_replaces_the_first_store(server):
    first, second = MemoryStore(), MemoryStore()
    calls: List[Dict[str, Any]] = []
    auth = TokenAuthenticator(
        "expired",
        "RT1",
        TOKEN_ENDPOINT,
        "cid",
        on_token_refresh=calls.append,
    )
    auth.add_store(first, url="first")
    auth.add_store(second, url=HOST)
    _org_names(DocuwareClient(HOST, authenticator=auth).login())
    assert first.saves == []
    assert [b["url"] for b in second.saves] == [HOST]
    assert len(calls) == 1


# --- bring your own token: the same initial tokens are passed on every start ---


def _token_start(
    store: MemoryStore,
    access: str = "AT1",
    refresh: str = "RT1",
) -> TokenAuthenticator:
    auth = TokenAuthenticator(access, refresh, TOKEN_ENDPOINT, "cid")
    _org_names(connect(url=HOST, authenticator=auth, credential_store=store))
    return auth


def test_token_restart_continues_with_refreshed_tokens(server):
    store = MemoryStore()
    for generation in range(1, 4):
        server.access_token += "x"  # the access token expires between two starts
        assert _token_start(store).refresh_token == "RT1" + "+" * generation
    # a start without authenticator= must not lose the link to the initial tokens
    server.access_token += "x"
    _org_names(connect(credential_store=store))
    assert _token_start(store).refresh_token == "RT1++++"


def test_token_new_tokens_replace_stored_ones(server):
    store = MemoryStore()
    server.access_token = "AT2"
    _token_start(store)
    server.access_token, server.refresh_token = "other_AT", "other_RT"
    assert _token_start(store, "other_AT", "other_RT").access_token == "other_AT"
    assert store.bundle is not None
    assert store.bundle["refresh_token"] == "other_RT"
    assert "initial_token_hash" not in store.bundle


def test_token_rejected_stored_tokens_raise(server):
    store = MemoryStore()
    server.access_token = "AT2"
    _token_start(store)
    server.access_token, server.refresh_token = "AT9", "RT9"
    with pytest.raises(errors.AccountError, match="expired or revoked"):
        _token_start(store)


# --- organization ---


@pytest.mark.parametrize("organization", ["Acme", "ACME", "1"])
def test_organization_accepted(server, organization):
    connect(url=HOST, username="u", password="p", organization=organization)


def _connect_password(**kwargs: Any) -> DocuwareClient:
    return connect(url=HOST, username="u", password="p", **kwargs)


def _connect_client_credentials(**kwargs: Any) -> DocuwareClient:
    return connect(
        url=HOST,
        authenticator=ClientCredentialsAuthenticator("c", "s"),
        **kwargs,
    )


def _connect_store(**kwargs: Any) -> DocuwareClient:
    return connect(credential_store=MemoryStore(_pkce_bundle()), **kwargs)


@pytest.mark.parametrize(
    "login",
    [_connect_password, _connect_client_credentials, _connect_store],
)
@pytest.mark.parametrize("from_env", [True, False])
def test_organization_mismatch_raises(server, monkeypatch, login, from_env):
    kwargs = {} if from_env else {"organization": "Other"}
    if from_env:
        monkeypatch.setenv("DW_ORG", "Other")
    with pytest.raises(errors.AccountError, match="'Other' is not available.*'Acme'"):
        login(**kwargs)


def test_organization_mismatch_does_not_save(server):
    store = MemoryStore()
    with pytest.raises(errors.AccountError):
        _connect_password(organization="Other", credential_store=store)
    assert store.saves == []


# --- explicit credentials against a store of another method ---


def test_explicit_password_wins_over_stored_tokens(server):
    store = MemoryStore(_pkce_bundle())
    client = connect(username="u", password="p", credential_store=store)
    assert isinstance(client.conn.authenticator, PasswordGrantAuthenticator)
    assert store.bundle == {
        "method": "password",
        "url": HOST,
        "username": "u",
        "password": "p",
    }


def test_password_from_environment_does_not_replace_stored_tokens(server, monkeypatch):
    monkeypatch.setenv("DW_USERNAME", "u")
    monkeypatch.setenv("DW_PASSWORD", "p")
    client = connect(credential_store=MemoryStore(_pkce_bundle()))
    assert isinstance(client.conn.authenticator, PkceAuthenticator)
