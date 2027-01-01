"""Names with umlauts match in both Unicode forms, filenames become NFC."""

from __future__ import annotations

import argparse
import io
import unicodedata
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest

from docuware import Document, DocuwareClient, structs, utils
from docuware.cli import dw as cli
from docuware.dialogs import ConditionParser

NFC = unicodedata.normalize("NFC", "Verträge")
NFD = unicodedata.normalize("NFD", "Verträge")
FORMS = pytest.mark.parametrize(
    "stored, key",
    [(NFC, NFD), (NFD, NFC), (NFC, NFD.upper())],
    ids=["nfd", "nfc", "upper"],
)


def test_forms_differ():
    assert NFC != NFD


@FORMS
def test_item_lookup_by_name(stored, key):
    item: Any = SimpleNamespace(id="1", name=stored)
    assert structs.first_item_by_id_or_name([item], key) is item


@FORMS
def test_search_field_lookup_by_label(stored, key):
    field = SimpleNamespace(id="CONTRACTS", name=stored)
    dialog: Any = SimpleNamespace(fields={"CONTRACTS": field})
    assert ConditionParser(dialog).field_by_name(key) is field


@FORMS
def test_cli_finds_file_cabinet(stored, key):
    fc = SimpleNamespace(name=stored)
    client: Any = SimpleNamespace(organizations=[SimpleNamespace(all_cabinets=[fc])])
    args = argparse.Namespace(file_cabinet=key)
    assert cli.get_file_cabinet(client, args) is fc


@FORMS
def test_cli_lists_file_cabinet(stored, key, monkeypatch, capsys):
    class Cabinet:
        name = stored
        dialogs: list[Any] = []

        def __str__(self) -> str:
            return "found"

    client: Any = SimpleNamespace(
        organizations=[SimpleNamespace(all_cabinets=[Cabinet()])],
    )
    monkeypatch.setattr(cli, "connect", lambda _args: client)
    with pytest.raises(SystemExit):
        cli.main(["list", "--file-cabinet", key])
    assert "found" in capsys.readouterr().out


def test_sanitize_filename_returns_nfc():
    assert utils.sanitize_filename(f"../{NFD}.pdf") == f"{NFC}.pdf"


@pytest.mark.parametrize("from_path", [True, False])
def test_upload_sends_nfc_filename(tmp_path, from_path):
    bodies: list[bytes] = []

    def upload(request: httpx2.Request) -> httpx2.Response:
        bodies.append(request.read())
        return httpx2.Response(200, json={"Id": "1", "ContentType": "text/plain"})

    client = DocuwareClient("https://example.com")
    client.conn.session = httpx2.Client(transport=httpx2.MockTransport(upload))
    cabinet: Any = SimpleNamespace(organization=SimpleNamespace(client=client))
    doc = Document({"Id": "1", "Links": [{"rel": "files", "href": "/files"}]}, cabinet)
    path = tmp_path / f"{NFD}.txt"
    path.write_bytes(b"x")
    stream = io.BytesIO(b"x")
    stream.name = str(path)
    doc.upload_attachment(path if from_path else stream)
    assert f'filename="{NFC}.txt"'.encode() in bodies[0]
