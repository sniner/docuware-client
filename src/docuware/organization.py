from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal, overload

from docuware import cidict, structs
from docuware.dialogs import Dialog
from docuware.filecabinet import Basket, FileCabinet
from docuware.users import Groups, Users

if TYPE_CHECKING:
    from docuware.client import DocuwareClient
    from docuware.conn import Connection

log = logging.getLogger(__name__)


class Organization:
    def __init__(self, config: dict, client: DocuwareClient):
        self.client = client
        self.name: str = config.get("Name", "")
        self.id: str = config.get("Id", "")
        self.endpoints = structs.Endpoints(config)
        self._info: cidict.CaseInsensitiveDict | None = None
        self._dialogs: Sequence[Dialog] | None = None
        self._all_cabinets: list[FileCabinet] | None = None

    @property
    def conn(self) -> Connection:
        return self.client.conn

    def _ensure_cabinets(self) -> list[FileCabinet]:
        if self._all_cabinets is None:
            result = self.client.conn.get_json(self.endpoints["filecabinets"])
            self._all_cabinets = [
                Basket(fc, self) if fc.get("IsBasket") else FileCabinet(fc, self)
                for fc in result.get("FileCabinet", [])
            ]
        return self._all_cabinets

    @property
    def all_cabinets(self) -> list[FileCabinet]:
        return self._ensure_cabinets()

    @property
    def file_cabinets(self) -> list[FileCabinet]:
        return [fc for fc in self._ensure_cabinets() if not fc.is_basket]

    @overload
    def file_cabinet(
        self,
        key: str,
        *,
        required: Literal[True],
    ) -> FileCabinet: ...

    @overload
    def file_cabinet(
        self,
        key: str,
        *,
        required: Literal[False] = False,
    ) -> FileCabinet | None: ...

    def file_cabinet(
        self,
        key: str,
        *,
        required: bool = False,
    ) -> FileCabinet | None:
        return structs.first_item_by_id_or_name(
            self.file_cabinets,
            key,
            required=required,
        )

    @property
    def baskets(self) -> list[Basket]:
        return [fc for fc in self._ensure_cabinets() if isinstance(fc, Basket)]

    @overload
    def basket(self, key: str, *, required: Literal[True]) -> Basket: ...

    @overload
    def basket(
        self,
        key: str,
        *,
        required: Literal[False] = False,
    ) -> Basket | None: ...

    def basket(self, key: str, *, required: bool = False) -> Basket | None:
        return structs.first_item_by_id_or_name(self.baskets, key, required=required)

    @property
    def my_tasks(self) -> Sequence:
        # Sorry, but couldn't figure out how to get "My tasks" list.
        raise NotImplementedError
        # result = self.client.conn.get_json(self.endpoints["workflowRequests"])
        # return tasks.MyTasks(result, self)

    @property
    def dialogs(self) -> Sequence[Dialog]:
        # It is unclear whether the dialogs here differ from those of FileCabinet or not.
        if self._dialogs is None:
            fc_by_id = {fc.id: fc for fc in self._ensure_cabinets()}
            result = self.client.conn.get_json(self.endpoints["dialogs"])
            self._dialogs = [
                Dialog.from_config(dlg, fc_by_id[dlg.get("FileCabinetId")])
                for dlg in result.get("Dialog", [])
                if dlg.get("$type") == "DialogInfo"
                and dlg.get("FileCabinetId") in fc_by_id
            ]
        return self._dialogs or []

    @overload
    def dialog(self, key: str, *, required: Literal[True]) -> Dialog: ...

    @overload
    def dialog(self, key: str, *, required: Literal[False] = False) -> Dialog | None: ...

    def dialog(self, key: str, *, required: bool = False) -> Dialog | None:
        return structs.first_item_by_id_or_name(self.dialogs, key, required=required)

    @property
    def info(self) -> cidict.CaseInsensitiveDict:
        if self._info is None:
            result = self.client.conn.get_json(self.endpoints["self"])
            self.endpoints = structs.Endpoints(result)
            self._info = cidict.CaseInsensitiveDict(result.get("AdditionalInfo", {}))
            # Remove empty lines; both fields may be absent entirely
            self._info["CompanyNames"] = [
                line for line in self._info.get("CompanyNames") or [] if line
            ] or [self.name]
            self._info["AddressLines"] = [
                line for line in self._info.get("AddressLines") or [] if line
            ]
        return self._info

    @property
    def users(self) -> Users:
        return Users(self)

    @property
    def groups(self) -> Groups:
        return Groups(self)

    def __str__(self) -> str:
        return f"{self.__class__.__name__} '{self.name}' [{self.id}]"
