from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from docuware.utils import safe_str

log = logging.getLogger(__name__)


class FieldType(str, Enum):
    def __str__(self):
        return self.value

    TEXT = "Text"
    DATE = "Date"
    DATETIME = "DateTime"
    KEYWORD = "Keyword"
    MEMO = "Memo"
    NUMERIC = "Numeric"


@dataclass
class FieldItem:
    name: str
    kind: FieldType
    value: Any
    attrs: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, str]:
        d = {
            "dbName": safe_str(self.name),
            "type": self.kind.value,
            "value": safe_str(self.value),
        }
        d.update({k: safe_str(v) for k, v in self.attrs.items()})
        return d


class ControlFile:
    """
    Generates .dwcontrol XML files for DocuWare Document Import.
    Reference: KBA-34830, KBA-36502
    """

    def __init__(
        self,
        *,
        basket: str | None = None,
        file_cabinet: str | None = None,
    ):
        self.basket = basket
        self.file_cabinet = file_cabinet
        self.fields: list[FieldItem] = []

    def add_field(
        self,
        name: str,
        value: Any,
        *,
        field_type: FieldType | None = None,
        culture: str | None = None,
        format: str | None = None,
        digits: int | None = None,
    ):
        """Adds a field with automatic type detection if not specified."""
        field_value: Any = value
        field_attrs: dict[str, Any] = {}
        if culture:
            field_attrs["culture"] = culture
        if format:
            field_attrs["format"] = format

        # Automatic type detection
        if field_type is None:
            if isinstance(value, datetime):
                field_type = FieldType.DATETIME
            elif isinstance(value, date):
                field_type = FieldType.DATE
            elif isinstance(value, (float, int, Decimal)):
                field_type = FieldType.NUMERIC
            else:
                field_type = FieldType.TEXT

        # Value serialization, format defaults and digits apply regardless of
        # whether the type was detected or given explicitly.
        if field_type == FieldType.DATETIME and isinstance(value, datetime):
            field_value = value.strftime("%d.%m.%Y %H:%M")
            field_attrs.setdefault("culture", "de-DE")
            field_attrs.setdefault("format", "dd.MM.yyyy H:mm")
        elif field_type == FieldType.DATE and isinstance(value, date):
            field_value = value.strftime("%d.%m.%Y")
            field_attrs.setdefault("culture", "de-DE")
            field_attrs.setdefault("format", "dd.MM.yyyy")
        elif field_type == FieldType.NUMERIC:
            if isinstance(value, Decimal):
                # "f" avoids forms like 1E+2
                field_value = f"{value:f}"
                digits = len(field_value.partition(".")[2]) if digits is None else digits
            if digits is not None:
                field_attrs["digits"] = digits
            elif isinstance(value, float):
                field_attrs["digits"] = 2

        self.fields.append(
            FieldItem(
                name=name,
                kind=field_type,
                value=field_value,
                attrs=field_attrs,
            ),
        )
        return self

    def to_xml(self) -> str:
        """Generates the pretty-printed XML string."""
        root = ET.Element(
            "ControlStatements",
            {
                "xmlns": "http://dev.docuware.com/Jobs/Control",
                "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
            },
        )
        page = ET.SubElement(root, "Page")

        if self.basket:
            ET.SubElement(page, "Basket", {"name": self.basket})

        if self.file_cabinet:
            ET.SubElement(page, "FileCabinet", {"name": self.file_cabinet})

        for f in self.fields:
            ET.SubElement(page, "Field", f.to_dict())

        if hasattr(ET, "indent"):
            ET.indent(root, space="  ")

        return ET.tostring(root, encoding="unicode", xml_declaration=False)

    def __str__(self) -> str:
        return self.to_xml()
