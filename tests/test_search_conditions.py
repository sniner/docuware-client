"""The forms of search conditions that the annotations of search() promise."""

from __future__ import annotations

from collections import UserList
from datetime import date
from types import MappingProxyType
from unittest.mock import MagicMock

import pytest

from docuware.dialogs import ConditionParser, SearchDialog, SearchField


@pytest.fixture
def parser() -> ConditionParser:
    dialog = MagicMock(spec=SearchDialog)
    fields = [SearchField({"DBFieldName": n}, dialog) for n in ("SUBJECT", "DOCDATE")]
    dialog.fields = {field.id: field for field in fields}
    return ConditionParser(dialog)


@pytest.mark.parametrize(
    "conditions",
    [
        ["SUBJECT=a", "DOCDATE=2026-01-01"],
        ("SUBJECT=a", "DOCDATE=2026-01-01"),
        UserList(["SUBJECT=a", "DOCDATE=2026-01-01"]),
        {"SUBJECT": "a", "DOCDATE": date(2026, 1, 1)},
        MappingProxyType({"SUBJECT": "a", "DOCDATE": date(2026, 1, 1)}),
    ],
    ids=["list", "tuple", "sequence", "dict", "mapping"],
)
def test_containers(parser, conditions):
    assert parser.parse(conditions) == [("SUBJECT", ["a"]), ("DOCDATE", ["2026-01-01"])]


@pytest.mark.parametrize("container", [list, tuple, UserList])
def test_range_with_open_end(parser, container):
    conditions = {"DOCDATE": container([date(2026, 1, 1), None])}
    assert parser.parse(conditions) == [("DOCDATE", ["2026-01-01", None])]
