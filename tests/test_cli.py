from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx2
import pytest

from docuware.cli import dw

URL = "https://acme.docuware.cloud/DocuWare/Platform"
SERVER = "https://dw.example.com"


def _links(**links: str) -> list[dict[str, str]]:
    return [{"rel": rel, "href": f"/dw/{href}"} for rel, href in links.items()]


def _section(id_: str, name: str) -> dict[str, Any]:
    return {
        "Id": id_,
        "ContentType": "application/pdf",
        "OriginalFileName": name,
        "Links": _links(self=f"sections/{id_}", fileDownload=f"sections/{id_}/data"),
    }


def _index_field(name: str, value: Any, system: bool = False) -> dict[str, Any]:
    return {
        "FieldName": name.upper(),
        "FieldLabel": name,
        "ItemElementName": "String",
        "Item": value,
        "SystemField": system,
    }


DOCUMENT = {
    "Id": 7,
    "Title": "Invoice",
    "ContentType": "application/pdf",
    "Fields": [
        _index_field("Subject", "Invoice 1"),
        _index_field("Empty", None),
        _index_field("Stored by", "jdoe", system=True),
    ],
    "Sections": [_section("7-1", "invoice.pdf"), _section("7-2", "terms.pdf")],
    "Links": _links(
        self="docs/7",
        fields="docs/7/fields",
        files="docs/7/files",
        fileDownload="docs/7/data",
    ),
}

ROUTES: dict[str, Any] = {
    "GET /DocuWare/Platform/Home/IdentityServiceInfo": {
        "IdentityServiceUrl": f"{SERVER}/id",
    },
    "GET /id/.well-known/openid-configuration": {"token_endpoint": f"{SERVER}/id/token"},
    "POST /id/token": {"access_token": "token"},
    "GET /DocuWare/Platform": {"Version": "7.11", "Links": _links(organizations="orgs")},
    "GET /dw/orgs": {
        "Organization": [
            {"Id": "1", "Name": "ACME", "Links": _links(filecabinets="fcs", self="org")},
        ],
    },
    "GET /dw/org": {
        "AdditionalInfo": {
            "CompanyNames": ["ACME Inc.", ""],
            "AddressLines": ["1 Main Street"],
            "Administrator": "Jane Doe",
            "EMail": "admin@example.com",
        },
    },
    "GET /dw/fcs": {
        "FileCabinet": [
            {
                "Id": "fc1",
                "Name": "Archive",
                "Links": _links(dialogs="dialogs", documents="docs"),
            },
            {
                "Id": "b1",
                "Name": "Inbox",
                "IsBasket": True,
                "Links": _links(dialogs="none"),
            },
        ],
    },
    "GET /dw/none": {"Dialog": []},
    "GET /dw/dialogs": {
        "Dialog": [
            {
                "$type": "DialogInfo",
                "Id": "dlg1",
                "Type": "Search",
                "DisplayName": "Default search",
                "Links": _links(self="dialogs/1"),
            },
        ],
    },
    "GET /dw/dialogs/1": {
        "Fields": [
            {
                "DBFieldName": "SUBJECT",
                "DlgLabel": "Subject",
                "DWFieldType": "Text",
                "Links": _links(simpleSelectList="dialogs/1/subjects"),
            },
        ],
        "Query": {"Links": _links(dialogExpression="query")},
    },
    "GET /dw/dialogs/1/subjects": {"Value": ["Invoice 1", "Invoice 2"]},
    "POST /dw/query": {
        "Count": {"Value": 1},
        "Items": [{"Id": 7, "Title": "Invoice", "Links": _links(self="docs/7")}],
    },
    "GET /dw/docs/7": DOCUMENT,
    "POST /dw/docs": DOCUMENT,
    "PUT /dw/docs/7/fields": {"Field": DOCUMENT["Fields"]},
    "POST /dw/docs/7/files": _section("7-3", "new.pdf"),
    "DELETE /dw/sections/7-1": {},
    "GET /dw/docs/7/data": httpx2.Response(
        200,
        content=b"document",
        headers={"Content-Disposition": 'attachment; filename="doc.pdf"'},
    ),
    "GET /dw/sections/7-1/data": httpx2.Response(200, content=b"first"),
    "GET /dw/sections/7-2/data": httpx2.Response(200, content=b"second"),
}


@dataclass
class Cli:
    """Runs dw-client against a small DocuWare stand-in."""

    capsys: pytest.CaptureFixture[bytes]
    credentials: Any
    routes: dict[str, Any] = field(default_factory=lambda: dict(ROUTES))
    requests: list[httpx2.Request] = field(default_factory=list)
    out: str = ""
    err: str = ""

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        answer = self.routes.get(f"{request.method} {request.url.path}")
        if answer is None:
            return httpx2.Response(404, json={"Message": "No such document"})
        if isinstance(answer, httpx2.Response):
            return httpx2.Response(
                answer.status_code,
                content=answer.content,
                headers=answer.headers,
            )
        return httpx2.Response(200, json=answer)

    def sent(self, method: str) -> list[httpx2.Request]:
        """Requests of ``method`` to the platform, without the login."""
        return [
            r for r in self.requests if r.method == method and r.url.path != "/id/token"
        ]

    def __call__(self, *argv: str) -> int:
        with pytest.MonkeyPatch.context() as patch:
            command = ["dw-client", "--credentials-file", str(self.credentials), *argv]
            patch.setattr("sys.argv", command)
            with pytest.raises(SystemExit) as exc:
                dw.main()
        captured = self.capsys.readouterr()
        self.out, self.err = captured.out.decode(), captured.err.decode()
        assert isinstance(exc.value.code, int)
        return exc.value.code


@pytest.fixture
def cli(monkeypatch, tmp_path, capsysbinary) -> Cli:
    for name in ("DW_URL", "DW_USERNAME", "DW_PASSWORD", "DW_ORG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    credentials = tmp_path / "config" / "login.json"
    credentials.parent.mkdir()
    login = {"url": SERVER, "username": "jdoe", "password": "example"}
    credentials.write_text(json.dumps(login))
    runner = Cli(capsysbinary, credentials)
    client = httpx2.Client
    monkeypatch.setattr(
        "docuware.conn.httpx2.Client",
        lambda **_: client(transport=httpx2.MockTransport(runner.handle)),
    )
    return runner


# --- login ---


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


def test_login_saves_credentials(cli):
    cli.credentials.unlink()
    assert cli("login", "--url", SERVER, "--username", "jdoe", "--password", "x") == 0
    assert json.loads(cli.credentials.read_text())["username"] == "jdoe"
    assert (cli.out, cli.err.strip()) == ("", "Login successful")


def test_login_saves_a_password_from_the_environment(cli, monkeypatch):
    cli.credentials.unlink()
    monkeypatch.setenv("DW_PASSWORD", "secret")
    assert cli("login", "--url", SERVER, "--username", "jdoe") == 0
    assert json.loads(cli.credentials.read_text())["password"] == "secret"


def test_command_without_login_names_the_login_command(cli):
    cli.credentials.unlink()
    assert cli("info") == 1
    assert "dw-client --credentials-file" in cli.err
    assert " login " in cli.err
    assert not cli.requests


# --- help ---


@pytest.mark.parametrize(
    "command",
    ["login", "list", "search", "get", "create", "update", "attach", "detach", "info"],
)
def test_help_describes_each_command(cli, command):
    assert cli("--help") == 0
    assert re.search(rf"^    {command} +\w+", cli.out, re.MULTILINE)
    assert cli(command, "--help") == 0


# --- list, info ---


def test_list(cli):
    assert cli("list") == 0
    assert [line.strip() for line in cli.out.splitlines()] == [
        "Organization 'ACME' [1]",
        "FileCabinet 'Archive' [fc1]",
        "SearchDialog 'Default search' [dlg1]",
        "Field 'Subject' [SUBJECT, Text]",
        "Basket 'Inbox' [b1]",
    ]


def test_list_filters_and_shows_field_values(cli):
    args = ("--file-cabinet", "ARCHIVE", "--dialog", "default SEARCH")
    assert cli("list", *args, "--field", "subject") == 0
    assert "Invoice 2" in cli.out
    assert "Inbox" not in cli.out


def test_info(cli):
    assert cli("info") == 0
    assert "ACME Inc." in cli.out
    assert "Administrator: Jane Doe" in cli.out


# --- search ---


def test_search_prints_documents(cli):
    assert cli("search", "--file-cabinet", "archive", "Subject=Inv*") == 0
    assert cli.out.startswith("1: Document 'Invoice' [7]")
    assert "Invoice 1" in cli.out
    assert "invoice.pdf" in cli.out
    assert "jdoe" not in cli.out
    body = json.loads(cli.sent("POST")[0].content)
    assert body["Condition"] == [{"DBName": "SUBJECT", "Value": ["Inv*"]}]


def test_search_order(cli):
    order = ("--order-by", "Subject:desc", "--order-by", "SUBJECT")
    assert cli("search", "--file-cabinet", "Archive", *order, "Subject=x") == 0
    assert json.loads(cli.sent("POST")[0].content)["SortOrder"] == [
        {"Field": "SUBJECT", "Direction": "Desc"},
        {"Field": "SUBJECT", "Direction": "Asc"},
    ]


@pytest.mark.parametrize(
    ("what", "files"),
    [
        ("document", {"doc.pdf"}),
        ("attachments", {"invoice.pdf", "terms.pdf"}),
        ("all", {"doc.pdf", "invoice.pdf", "terms.pdf"}),
    ],
)
def test_search_download(cli, tmp_path, what, files):
    args = ("--file-cabinet", "Archive", "--download", what, "Subject=x")
    assert cli("--verbose", "search", *args) == 0
    assert {p.name for p in tmp_path.iterdir() if p.is_file()} == files
    assert cli.err.count("Downloaded") == len(files)
    assert "jdoe" in cli.out


def test_search_without_conditions(cli):
    assert cli("search", "--file-cabinet", "Archive") == 1
    assert "FIELDNAME=VALUE" in cli.err


def test_search_in_cabinet_without_search_dialog(cli):
    assert cli("search", "--file-cabinet", "Inbox", "Subject=x") == 1
    assert "Inbox" in cli.err
    assert "no search dialog" in cli.err


# --- get ---


def test_get_prints_document(cli):
    assert cli("get", "--file-cabinet", "Archive", "--id", "7") == 0
    assert cli.out.startswith("Document 'Invoice' [7]")
    assert "terms.pdf" in cli.out


@pytest.mark.parametrize(
    ("attachment", "content"),
    [("document", "document"), ("7-2", "second")],
)
def test_get_writes_to_stdout(cli, attachment, content):
    args = ("--file-cabinet", "Archive", "--id", "7", "--attachment", attachment)
    assert cli("get", *args) == 0
    assert cli.out == content


def test_get_to_file_and_directory(cli, tmp_path):
    args = ("get", "--file-cabinet", "Archive", "--id", "7", "--attachment")
    assert cli(*args, "7-1", "--output", str(tmp_path / "own.pdf")) == 0
    assert (tmp_path / "own.pdf").read_bytes() == b"first"
    (tmp_path / "all").mkdir()
    assert cli(*args, "*", "--output", str(tmp_path / "all")) == 0
    assert {p.name for p in (tmp_path / "all").iterdir()} == {"invoice.pdf", "terms.pdf"}


def test_get_all_needs_a_directory(cli):
    args = ("--file-cabinet", "Archive", "--id", "7", "--attachment", "*")
    assert cli("get", *args) == 1
    assert "--output" in cli.err


def test_get_passes_annotations_option(cli):
    args = ("--file-cabinet", "Archive", "--id", "7", "--attachment", "7-1")
    assert cli("get", *args, "--annotations") == 0
    assert cli.requests[-1].url.params["keepAnnotations"] == "true"
    assert cli("get", *args) == 0
    assert cli.requests[-1].url.params["keepAnnotations"] == "false"


# --- create, update, attach, detach ---


def test_create_with_file(cli, tmp_path):
    file = tmp_path / "new.pdf"
    file.write_bytes(b"content")
    args = ("--file-cabinet", "Archive", "--file", str(file), "Subject=a=b")
    assert cli("create", *args) == 0
    create, upload = cli.sent("POST")
    assert json.loads(create.content)["Fields"][0]["Item"] == "a=b"
    assert b"content" in upload.content
    assert cli.out.splitlines() == [
        "Created document: Document 'Invoice' [7]",
        "Uploaded attachment: Attachment 'new.pdf' [7-3, application/pdf]",
    ]


def test_create_with_missing_file_creates_nothing(cli):
    args = ("--file-cabinet", "Archive", "--file", "missing.pdf", "Subject=x")
    assert cli("create", *args) == 1
    assert "missing.pdf" in cli.err
    assert not cli.sent("POST")


def test_create_names_the_document_if_the_upload_fails(cli, tmp_path):
    (tmp_path / "new.pdf").write_bytes(b"content")
    cli.routes["POST /dw/docs/7/files"] = httpx2.Response(500, json={"Message": "Full"})
    args = ("--file-cabinet", "Archive", "--file", "new.pdf", "Subject=x")
    assert cli("create", *args) == 1
    assert "Full" in cli.err
    assert "attach" in cli.err
    assert "--id 7" in cli.err


@pytest.mark.parametrize("command", [("create",), ("update", "--id", "7")])
def test_invalid_field_changes_nothing(cli, command):
    assert cli(*command, "--file-cabinet", "Archive", "Subject=x", "Amount") == 1
    assert "'Amount'" in cli.err
    assert "FIELDNAME=VALUE" in cli.err
    assert not cli.sent("POST")
    assert not cli.sent("PUT")


def test_update(cli):
    assert cli("update", "--file-cabinet", "Archive", "--id", "7", "Subject=new") == 0
    assert json.loads(cli.sent("PUT")[0].content)["Field"][0]["Item"] == "new"
    assert cli.out == "Updated document: Document 'Invoice' [7]\n"


def test_update_without_fields(cli):
    assert cli("update", "--file-cabinet", "Archive", "--id", "7") == 1
    assert "FIELDNAME=VALUE" in cli.err
    assert not cli.sent("PUT")


def test_attach(cli, tmp_path):
    (tmp_path / "new.pdf").write_bytes(b"content")
    args = ("--file-cabinet", "Archive", "--id", "7", "--file", "new.pdf")
    assert cli("attach", *args) == 0
    assert cli.out == "Added attachment: Attachment 'new.pdf' [7-3, application/pdf]\n"


def test_detach(cli):
    args = ("--file-cabinet", "Archive", "--id", "7", "--attachment-id", "7-1")
    assert cli("detach", *args) == 0
    assert [r.url.path for r in cli.sent("DELETE")] == ["/dw/sections/7-1"]
    assert cli.out == (
        "Deleted attachment: Attachment 'invoice.pdf' [7-1, application/pdf]\n"
    )


# --- errors of all commands ---


@pytest.mark.parametrize(
    "command",
    [
        ("search", "Subject=x"),
        ("get", "--id", "7"),
        ("create", "Subject=x"),
        ("update", "--id", "7", "Subject=x"),
        ("attach", "--id", "7", "--file", "login.json"),
        ("detach", "--id", "7", "--attachment-id", "7-1"),
    ],
)
def test_unknown_file_cabinet(cli, command, tmp_path):
    (tmp_path / "login.json").touch()
    assert cli(*command, "--file-cabinet", "Archiv") == 1
    assert "'Archiv'" in cli.err
    assert " list` to see the names" in cli.err
    assert cli.out == ""


@pytest.mark.parametrize(
    "command",
    [
        ("get", "--attachment", "7-9"),
        ("detach", "--attachment-id", "7-9"),
    ],
)
def test_unknown_attachment(cli, command):
    assert cli(*command, "--file-cabinet", "Archive", "--id", "7") == 1
    assert "'7-9'" in cli.err
    assert not cli.sent("DELETE")


def test_unknown_document(cli):
    assert cli("get", "--file-cabinet", "Archive", "--id", "8") == 1
    assert cli.err.startswith("ERROR: ")
    assert "No such document" in cli.err


def test_unexpected_error_has_a_traceback_only_with_verbose(cli, monkeypatch):
    def fail(*_args: Any) -> None:
        raise RuntimeError("something else")

    monkeypatch.setattr("docuware.FileCabinet.get_document", fail)
    args = ("get", "--file-cabinet", "Archive", "--id", "7")
    assert cli(*args) == 1
    assert "something else" in cli.err
    assert "Traceback" not in cli.err
    assert cli("--verbose", *args) == 1
    assert "Traceback" in cli.err
