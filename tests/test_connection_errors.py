"""Errors below HTTP are library exceptions and still httpx2 exceptions."""

from __future__ import annotations

import sys
from unittest.mock import patch

import httpx2
import pytest

from docuware import (
    ConnectionFailedError,
    DocuwareClient,
    DocuwareClientException,
    TokenAuthenticator,
    TokenRequestError,
    errors,
    oauth,
    parser,
)
from docuware.cli import dw as cli

BASE = "https://dw.example.com"
CAUSES = [
    httpx2.ConnectError,
    httpx2.ConnectTimeout,
    httpx2.ReadTimeout,
    httpx2.RemoteProtocolError,
    httpx2.TransportError,
]


def _client(handler) -> DocuwareClient:
    client = DocuwareClient(BASE)
    client.conn.session = httpx2.Client(transport=httpx2.MockTransport(handler))
    return client


@pytest.mark.parametrize("cause", CAUSES)
def test_request_error_has_both_types(cause):
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise cause("broken", request=request)

    with pytest.raises(ConnectionFailedError, match="broken") as exc:
        _client(fail).conn.get("/x")
    assert isinstance(exc.value, DocuwareClientException)
    assert isinstance(exc.value, cause)
    assert exc.value.url == f"{BASE}/x"
    assert exc.value.request.url == f"{BASE}/x"
    assert type(exc.value.__cause__) is cause


def test_error_without_message_names_the_cause():
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("")

    with pytest.raises(ConnectionFailedError, match="ReadTimeout"):
        _client(fail).conn.get("/x")


def _refresh() -> None:
    auth = TokenAuthenticator("AT", "RT", f"{BASE}/token", "cid")
    auth.authenticate(DocuwareClient(BASE).conn)


def _exchange() -> None:
    oauth.exchange_pkce_code(
        "code",
        "verifier",
        "http://localhost",
        f"{BASE}/token",
        "cid",
    )


@pytest.mark.parametrize("call", [_refresh, _exchange])
def test_token_endpoint_unreachable(call):
    with patch("httpx2.post", side_effect=httpx2.ConnectError("refused")):
        with pytest.raises(ConnectionFailedError, match="refused"):
            call()


@pytest.mark.parametrize("call", [_refresh, _exchange])
def test_token_endpoint_server_error(call):
    answer = httpx2.Response(503, request=httpx2.Request("POST", f"{BASE}/token"))
    with patch("httpx2.post", return_value=answer):
        with pytest.raises(TokenRequestError, match="HTTP 503") as exc:
            call()
    assert isinstance(exc.value, httpx2.HTTPStatusError)
    assert exc.value.status_code == exc.value.response.status_code == 503


def test_malformed_search_condition():
    with pytest.raises(errors.SearchConditionError, match="a b=c") as exc:
        parser.parse_search_condition("a b=c")
    assert isinstance(exc.value, ValueError)


def test_cli_reports_unreachable_server(monkeypatch, tmp_path, capsys):
    def refuse(**_):
        with errors.translate_transport_errors(BASE):
            raise httpx2.ConnectError("refused")

    monkeypatch.setattr("docuware.connect", refuse)
    monkeypatch.setattr(
        sys,
        "argv",
        ["dw-client", "--credentials-file", str(tmp_path / "c"), "login"],
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert capsys.readouterr().err == f"ERROR: [{BASE}] refused\n"
