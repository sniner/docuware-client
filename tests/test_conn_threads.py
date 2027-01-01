"""Several threads share a client whose access token expires."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx2
import pytest

from docuware import (
    ClientCredentialsAuthenticator,
    DocuwareClient,
    PasswordGrantAuthenticator,
    TokenAuthenticator,
    errors,
)
from docuware.auth import Authenticator

BASE = "https://dw.example.com"
THREADS = 4


class Server:
    """Rejects the first request of every thread together, then wants a new token."""

    def __init__(self) -> None:
        self.valid = "AT1"
        self.grants: list[dict[str, str]] = []
        self.authorizations: list[str | None] = []
        self.rejected = threading.Barrier(THREADS, timeout=5)

    def issue(self, form: dict[str, str]) -> dict[str, str]:
        self.grants.append(form)
        self.valid = f"AT{len(self.grants) + 1}"
        return {"access_token": self.valid, "refresh_token": f"RT{len(self.grants) + 1}"}

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        authorization = request.headers.get("Authorization")
        if path.endswith("/IdentityServiceInfo"):
            return httpx2.Response(200, json={"IdentityServiceUrl": f"{BASE}/Identity"})
        if path.endswith("/openid-configuration"):
            return httpx2.Response(200, json={"token_endpoint": f"{BASE}/token"})
        if path == "/token":
            assert authorization is None
            form = dict(httpx2.QueryParams(request.read().decode()))
            return httpx2.Response(200, json=self.issue(form))
        self.authorizations.append(authorization)
        if authorization != f"Bearer {self.valid}":
            self.rejected.wait()
            return httpx2.Response(401)
        return httpx2.Response(200, json={"ok": True})


@pytest.fixture
def server(monkeypatch):
    srv = Server()

    def refresh(url: str, *, data: dict[str, str], **_: Any) -> httpx2.Response:
        return httpx2.Response(
            200,
            json=srv.issue(data),
            request=httpx2.Request("POST", url),
        )

    monkeypatch.setattr("docuware.auth.httpx2.post", refresh)
    return srv


@pytest.mark.parametrize(
    "authenticator",
    [
        TokenAuthenticator("expired", "RT1", f"{BASE}/token", "cid"),
        PasswordGrantAuthenticator("user", "secret"),
        ClientCredentialsAuthenticator("cid", "secret"),
    ],
    ids=lambda a: a.METHOD,
)
def test_threads_share_one_renewal(server, authenticator: Authenticator):
    conn = DocuwareClient(BASE, authenticator=authenticator).conn
    conn.session = httpx2.Client(transport=httpx2.MockTransport(server.handle))
    authenticator.login(conn)
    logins = len(server.grants)
    server.valid = "changed"  # the access token expires

    with ThreadPoolExecutor(THREADS) as pool:
        results = list(pool.map(lambda _: conn.get_json("/x")["ok"], range(THREADS)))

    assert results == [True] * THREADS
    assert len(server.grants) - logins == 1
    # no request went out without a token while another thread was renewing it
    assert None not in server.authorizations


def test_next_expiry_renews_again(server):
    server.rejected = threading.Barrier(1)
    auth = TokenAuthenticator("expired", "RT1", f"{BASE}/token", "cid")
    conn = DocuwareClient(BASE, authenticator=auth).conn
    conn.session = httpx2.Client(transport=httpx2.MockTransport(server.handle))
    auth.login(conn)
    conn.get_json("/x")
    server.valid = "changed"
    conn.get_json("/x")
    assert [g["refresh_token"] for g in server.grants] == ["RT1", "RT2"]


def test_failed_renewal_releases_the_lock(server, monkeypatch):
    server.rejected = threading.Barrier(1)
    auth = TokenAuthenticator("expired", "RT1", f"{BASE}/token", "cid")
    conn = DocuwareClient(BASE, authenticator=auth).conn
    conn.session = httpx2.Client(transport=httpx2.MockTransport(server.handle))
    auth.login(conn)
    with monkeypatch.context() as m:
        m.setattr(
            "docuware.auth.httpx2.post",
            lambda url, **_: httpx2.Response(400, request=httpx2.Request("POST", url)),
        )
        with pytest.raises(errors.AccountError):
            conn.get_json("/x")
    assert conn.get_json("/x")["ok"] is True
