"""Saving of credentials, failed logins and rejected requests."""

from __future__ import annotations

from typing import Any

import httpx2
import pytest

import docuware
from docuware.conn import Connection

BASE = "https://dw.example.com"
TOKEN_URL = f"{BASE}/id/token"


# --- connect() ---


@pytest.fixture
def server(monkeypatch):
    """A DocuWare stand-in for connect(); returns the HTTP clients it made."""
    answers = {
        "/DocuWare/Platform/Home/IdentityServiceInfo": {"IdentityServiceUrl": BASE},
        "/.well-known/openid-configuration": {"token_endpoint": TOKEN_URL},
        "/id/token": {"access_token": "token"},
        "/DocuWare/Platform": {"Version": "7.11", "Links": []},
    }

    def handle(request: httpx2.Request) -> httpx2.Response:
        if b"password=wrong" in request.content:
            return httpx2.Response(400, json={"error": "invalid_grant"})
        return httpx2.Response(200, json=answers[request.url.path])

    clients: list[httpx2.Client] = []
    original = httpx2.Client

    def make_client(**_: Any) -> httpx2.Client:
        clients.append(original(transport=httpx2.MockTransport(handle)))
        return clients[-1]

    monkeypatch.setattr("docuware.conn.httpx2.Client", make_client)
    for name in ("DW_URL", "DW_USERNAME", "DW_PASSWORD", "DW_ORG", "DW_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)
    return clients


class MemoryStore(docuware.CredentialStore):
    def __init__(self, bundle: dict[str, Any] | None = None):
        self.bundle = bundle

    def load(self) -> dict[str, Any] | None:
        return self.bundle

    def save(self, bundle: dict[str, Any]) -> None:
        self.bundle = bundle


def test_password_from_environment_is_not_saved(server, monkeypatch):
    monkeypatch.setenv("DW_PASSWORD", "secret")
    store = MemoryStore()
    docuware.connect(BASE, "jdoe", credential_store=store)
    assert store.bundle is None
    stored = {"method": "password", "url": BASE, "username": "jdoe", "password": "old"}
    store = MemoryStore(dict(stored))
    docuware.connect(credential_store=store)
    assert store.bundle == stored


def test_password_argument_is_saved_even_if_the_environment_has_one(server, monkeypatch):
    monkeypatch.setenv("DW_PASSWORD", "secret")
    store = MemoryStore()
    docuware.connect(BASE, "jdoe", "argument", credential_store=store)
    assert store.bundle is not None
    assert store.bundle["password"] == "argument"


def test_failed_login_closes_the_connection(server):
    with pytest.raises(docuware.AccountError):
        docuware.connect(BASE, "jdoe", "wrong")
    assert server[0].is_closed


# --- Connection ---


def _rejecting_connection(status: int) -> Connection:
    conn = Connection(
        BASE,
        authenticator=docuware.TokenAuthenticator("at", "", TOKEN_URL, "client"),
    )
    transport = httpx2.MockTransport(
        lambda _: httpx2.Response(status, json={"Message": "No right to delete"}),
    )
    conn.session = httpx2.Client(transport=transport)
    return conn


def test_missing_right_shows_the_message_of_the_server():
    with pytest.raises(docuware.ResourceError, match="No right to delete") as exc:
        _rejecting_connection(403).get("/doc")
    assert exc.value.status_code == 403


def test_rejected_token_without_refresh_token_is_an_account_error():
    with pytest.raises(docuware.AccountError, match="cannot refresh"):
        _rejecting_connection(401).get("/doc")


def test_timeout_is_read_when_connecting(monkeypatch):
    monkeypatch.setenv("DW_TIMEOUT", "7.5")
    assert Connection(BASE).session.timeout.read == 7.5
    monkeypatch.setenv("DW_TIMEOUT", "30s")
    with pytest.raises(docuware.DataError, match="DW_TIMEOUT"):
        Connection(BASE)
