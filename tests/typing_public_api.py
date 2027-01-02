"""Calls as users write them, for the type checker only.

pytest does not collect this file and nothing here runs. basedpyright reports an
error if the annotations of the public API no longer fit.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import assert_type

import docuware


def navigate(client: docuware.DocuwareClient) -> None:
    assert_type(client.organizations, list[docuware.Organization])
    for org in client.organizations:
        assert_type(org, docuware.Organization)
        assert_type(org.file_cabinet("Archive"), docuware.FileCabinet | None)
        assert_type(org.basket("Inbox", required=True), docuware.Basket)
        assert_type(org.dialogs[0], docuware.Dialog)
        assert_type(org.dialog("Search", required=True), docuware.Dialog)
    org = client.organization("ACME", required=True)
    assert_type(org, docuware.Organization)
    cabinet = org.file_cabinet("Archive", required=True)
    assert_type(cabinet, docuware.FileCabinet)
    assert_type(cabinet.endpoints["documents"], str)
    dialog = cabinet.search_dialog(required=True)
    assert_type(dialog, docuware.SearchDialog)
    assert_type(dialog.is_default, bool)
    assert_type(dialog.fields["SUBJECT"], docuware.SearchField)


def search(dialog: docuware.SearchDialog, conditions: dict[str, str]) -> None:
    dialog.search("SUBJECT=Invoice")
    dialog.search(["SUBJECT=Invoice", "AMOUNT=10,20"])
    dialog.search(("SUBJECT=Invoice", "AMOUNT=10,20"))
    dialog.search(conditions)
    dialog.search({"SUBJECT": None, "AMOUNT": Decimal("9.99"), "NUMBER": 1})
    dialog.search({"DOCDATE": [date(2026, 1, 1), None]})
    dialog.search({"DOCDATE": (date(2026, 1, 1), date(2026, 12, 31))})
    mapping: Mapping[str, str | date] = {"DOCDATE": date(2026, 1, 1)}
    result = dialog.search(
        mapping,
        operation=docuware.Operation.OR,
        order_by=[("DOCDATE", "desc")],
    )
    assert_type(result, docuware.SearchResult)
    for item in result:
        assert_type(item, docuware.SearchResultItem)
        assert_type(item.document, docuware.Document)


def documents(cabinet: docuware.FileCabinet) -> None:
    document = cabinet.create_document({"SUBJECT": "Invoice"})
    assert_type(document, docuware.Document)
    assert_type(document.id, int)
    assert_type(document.field("SUBJECT"), docuware.FieldValue | None)
    attachment = document.upload_attachment("invoice.pdf")
    assert_type(attachment, docuware.DocumentAttachment)
    assert_type(attachment.id, str)
    assert_type(attachment.filename, str | None)
    assert_type(attachment.text(), str)
    for file in (
        document.download(),
        document.download_all(),
        document.thumbnail(),
        attachment.download(),
    ):
        assert_type(file, docuware.Download)
        data, content_type, filename = file
        assert_type(data, bytes)
        assert_type(content_type, str)
        assert_type(filename, str)
    document.update({"SUBJECT": "Paid"}).delete()


def users(org: docuware.Organization) -> None:
    user = org.users["jdoe"]
    assert_type(user, docuware.User)
    assert_type(org.users.get("jdoe"), docuware.User | None)
    group = org.groups["Accounting"]
    assert_type(group, docuware.Group)
    user.add_to_group(group)
    assert_type(group.users, list[docuware.User])
    assert_type(user.groups, list[docuware.Group])
    new = docuware.User(first_name="Jane", last_name="Doe")
    assert_type(org.users.add(new, password="example"), docuware.User | None)
