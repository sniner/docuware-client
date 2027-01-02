"""Names of downloaded files and how they are written."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from docuware import utils
from docuware.document import DocumentAttachment
from docuware.types import Download


@pytest.mark.parametrize(
    ("annotations", "mime", "name"),
    [
        (True, "application/pdf", "letter.pdf"),
        (True, "text/plain", "letter.docx"),
        (False, "application/pdf", "letter.docx"),
    ],
)
def test_attachment_converted_to_pdf_is_named_pdf(annotations, mime, name):
    document = MagicMock()
    document.client.conn.get_bytes.return_value = Download(b"", mime, "x")
    config = {
        "Id": "1-1",
        "OriginalFileName": "letter.docx",
        "Links": [{"rel": "fileDownload", "href": "/data"}],
    }
    attachment = DocumentAttachment(config, document)
    assert attachment.download(keep_annotations=annotations)[2] == name


def test_write_binary_file_keeps_a_file_created_meanwhile(tmp_path, monkeypatch):
    path = tmp_path / "a.pdf"
    original = utils.unique_filename

    def race(wanted):
        result = original(wanted)
        if result == path:
            path.write_bytes(b"other")
        return result

    monkeypatch.setattr(utils, "unique_filename", race)
    assert utils.write_binary_file(b"mine", path) == tmp_path / "a(1).pdf"
    assert path.read_bytes() == b"other"
