from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal, overload

from docuware import document, structs
from docuware.dialogs import Dialog, SearchDialog

if TYPE_CHECKING:
    from docuware.organization import Organization

log = logging.getLogger(__name__)


class FileCabinet:
    def __init__(self, config: dict, organization: Organization):
        self.organization = organization
        self.name: str = config.get("Name", "")
        self.id: str = config.get("Id", "")
        self.is_basket: bool = bool(config.get("IsBasket", False))
        self.endpoints = structs.Endpoints(config)
        self._dialogs: list[Dialog] | None = None

    @property
    def dialogs(self) -> list[Dialog]:
        if self._dialogs is None:
            result = self.organization.client.conn.get_json(self.endpoints["dialogs"])
            self._dialogs = [
                Dialog.from_config(dlg, self)
                for dlg in result.get("Dialog", [])
                # Only DialogInfo entries are user-facing dialogs. IDs containing "_"
                # are mobile-specific or internal system copies; skip them.
                if dlg.get("$type") == "DialogInfo" and "_" not in dlg.get("Id", "")
            ]
        return self._dialogs or []

    @overload
    def dialog(self, key: str, *, required: Literal[True]) -> Dialog: ...

    @overload
    def dialog(
        self,
        key: str,
        *,
        required: Literal[False] = False,
    ) -> Dialog | None: ...

    def dialog(self, key: str, *, required: bool = False) -> Dialog | None:
        return structs.first_item_by_id_or_name(self.dialogs, key, required=required)

    @overload
    def search_dialog(
        self,
        key: str | None = None,
        *,
        required: Literal[True],
    ) -> SearchDialog: ...

    @overload
    def search_dialog(
        self,
        key: str | None = None,
        *,
        required: Literal[False] = False,
    ) -> SearchDialog | None: ...

    def search_dialog(
        self,
        key: str | None = None,
        *,
        required: bool = False,
    ) -> SearchDialog | None:
        search_dlgs = [dlg for dlg in self.dialogs if isinstance(dlg, SearchDialog)]
        if key:
            return structs.first_item_by_id_or_name(search_dlgs, key, required=required)
        # Prefer the dialog marked IsDefault; fall back to the first available one
        result = next((dlg for dlg in search_dlgs if dlg.is_default), None) or (
            search_dlgs[0] if search_dlgs else None
        )
        if result is None and required:
            raise KeyError("SearchDialog")
        return result

    def create_document(
        self,
        fields: dict[str, Any] | None = None,
    ) -> document.Document:
        endpoint = self.endpoints["documents"]

        # Create data record (no file)
        json_fields = []
        if fields:
            for key, value in fields.items():
                type_name, value = structs.python_to_dw_field(value)
                json_fields.append(
                    {"FieldName": key, "Item": value, "ItemElementName": type_name},
                )
        data = {"Fields": json_fields}

        resp = self.organization.client.conn.post_json(endpoint, json=data)
        # Response should comprise the created document
        return document.Document(resp, self)

    def get_document(self, doc_id: str | int) -> document.Document:
        url = f"{self.endpoints['documents']}/{doc_id}"
        data = self.organization.client.conn.get_json(url)
        return document.Document(data, self)

    def __str__(self) -> str:
        return f"{self.__class__.__name__} '{self.name}' [{self.id}]"


class Basket(FileCabinet):
    """A DocuWare basket. Thin subclass of FileCabinet for type distinction."""
