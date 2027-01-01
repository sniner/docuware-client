"""connect() called the way the README and docs/oauth2-setup.md show it."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx
import pytest

from docuware import (
    ClientCredentialsAuthenticator,
    CredentialStore,
    DocuwareClient,
    TokenAuthenticator,
    connect,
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
            return httpx.Response(200, json={"Version": "7.11", "Links": links, "Resources": []})
        if request.headers.get("Authorization") != f"Bearer {self.access_token}":
            return httpx.Response(401)
        return httpx.Response(200, json={"Organization": [{"Id": "1", "Name": "Acme"}]})

    def refresh(self, url: str, *, data: Dict[str, Any], verify: bool, **_: Any) -> httpx.Response:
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


# --- URL without scheme ---


@pytest.mark.parametrize("url", [HOST, "acme", f"https://{HOST}", f"https://{HOST}/DocuWare"])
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

    auth = TokenAuthenticator("expired", "RT1", TOKEN_ENDPOINT, "cid", on_token_refresh=callback)
    _org_names(connect(url=HOST, authenticator=auth, credential_store=store))
    # the store is already up to date when the callback runs
    assert calls == [("RT1+", "RT1+")]
    assert store.bundle is not None
    assert store.bundle["url"] == HOST


def test_add_store_twice_replaces_the_first_store(server):
    first, second = MemoryStore(), MemoryStore()
    calls: List[Dict[str, Any]] = []
    auth = TokenAuthenticator(
        "expired", "RT1", TOKEN_ENDPOINT, "cid", on_token_refresh=calls.append
    )
    auth.add_store(first, url="first")
    auth.add_store(second, url=HOST)
    _org_names(DocuwareClient(HOST, authenticator=auth).login())
    assert first.saves == []
    assert [b["url"] for b in second.saves] == [HOST]
    assert len(calls) == 1
