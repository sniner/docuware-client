from __future__ import annotations

import pytest

from docuware.cli import dw

URL = "https://acme.docuware.cloud/DocuWare/Platform"


def test_login_url_keeps_its_case(monkeypatch):
    monkeypatch.setattr("sys.argv", ["dw-client", "login", "--url", URL])
    assert dw.parse_arguments().url == URL


def test_login_passes_url_to_connect(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("docuware.connect", lambda **kwargs: calls.append(kwargs))
    cred_file = str(tmp_path / "cred")
    monkeypatch.setattr(
        "sys.argv",
        ["dw-client", "--credentials-file", cred_file, "login", "--url", URL],
    )
    with pytest.raises(SystemExit) as exc:
        dw.main()
    assert exc.value.code == 0
    assert calls[0]["url"] == URL
