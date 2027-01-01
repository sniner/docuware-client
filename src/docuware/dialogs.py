from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING, Any, ClassVar

from docuware import document, errors, fields, parser, structs, types, utils

# Re-exported here for backwards compatibility; canonical home is docuware.types.
from docuware.types import Operation, QuoteMode

if TYPE_CHECKING:
    from docuware.conn import Connection
    from docuware.filecabinet import FileCabinet

log = logging.getLogger(__name__)

_QUOTE_CHARS: dict[QuoteMode, frozenset] = {
    QuoteMode.NONE: frozenset(),
    QuoteMode.PARTIAL: frozenset('()"'),
    QuoteMode.ALL: frozenset('()"?*'),
}


class Dialog:
    def __init__(self, config: dict, file_cabinet: FileCabinet):
        self.file_cabinet = file_cabinet
        self.client = file_cabinet.organization.client
        # DisplayName is optional in the XSD; fall back to Id so name is never empty
        self.name: str = config.get("DisplayName") or config.get("Id", "")
        self.type: str | None = config.get("Type")
        self.id: str = config.get("Id", "")
        self.is_default: bool = bool(config.get("IsDefault", False))
        self.associated_dialog_id: str = config.get("AssignedDialogId", "")
        self.endpoints = structs.Endpoints(config)
        self._fields: dict[str, SearchField] | None = None

    @staticmethod
    def from_config(config: dict, file_cabinet: FileCabinet) -> Dialog:
        dlg_type = config.get("Type")
        if dlg_type == "Search":
            return SearchDialog(config, file_cabinet)
        elif dlg_type == "Store":
            return StoreDialog(config, file_cabinet)
        elif dlg_type == "ResultList":
            return ResultListDialog(config, file_cabinet)
        elif dlg_type == "TaskList":
            return TaskListDialog(config, file_cabinet)
        elif dlg_type == "InfoDialog":
            return InfoDialog(config, file_cabinet)
        elif dlg_type == "ResultTree":
            return ResultTree(config, file_cabinet)
        return Dialog(config, file_cabinet)

    def _load(self) -> None:
        """Fetch the full dialog config and populate fields. Results are cached."""
        if self._fields is not None:
            return
        config = self.client.conn.get_json(self.endpoints["self"])
        self._fields = {
            f.id: f for f in [SearchField(fld, self) for fld in config.get("Fields", [])]
        }
        try:
            self._on_loaded(config)
        except Exception:
            # Otherwise the next call would take the dialog for loaded
            self._fields = None
            raise

    def _on_loaded(self, config: dict) -> None:
        """Hook called after _load() populates fields. Override in subclasses."""

    @property
    def associated_dialog(self) -> Dialog | None:
        if not self.associated_dialog_id:
            return None
        return self.file_cabinet.dialog(self.associated_dialog_id)

    @property
    def fields(self) -> dict[str, SearchField]:
        return {}

    def __str__(self) -> str:
        return f"{self.__class__.__name__} '{self.name}' [{self.id}]"


class StoreDialog(Dialog):
    @property
    def fields(self) -> dict[str, SearchField]:
        self._load()
        return self._fields or {}


class ResultListDialog(Dialog):
    pass


class InfoDialog(Dialog):
    pass


class ResultTree(Dialog):
    pass


class TaskListDialog(Dialog):
    @property
    def fields(self) -> dict[str, SearchField]:
        self._load()
        return self._fields or {}


class SearchDialog(Dialog):
    def __init__(self, config: dict, file_cabinet: FileCabinet):
        super().__init__(config, file_cabinet)
        self._query: SearchQuery | None = None

    def _on_loaded(self, config: dict) -> None:
        query_config = config.get("Query", {})
        q_endpoints = structs.Endpoints(query_config)
        if "dialogExpression" not in q_endpoints:
            raise errors.InternalError("Endpoint 'dialogExpression' missing")
        # NB: SearchQuery depends on self.fields being populated first
        self._query = SearchQuery(query_config, self)

    @property
    def fields(self) -> dict[str, SearchField]:
        self._load()
        return self._fields or {}

    def search(
        self,
        conditions: types.SearchConditionsT,
        operation: str | Operation | None = None,
        order_by: types.OrderByT | None = None,
        quote: QuoteMode = QuoteMode.PARTIAL,
    ) -> SearchResult:
        self._load()
        assert self._query is not None
        return self._query.search(
            conditions=conditions,
            operation=operation,
            order_by=order_by,
            quote=quote,
        )


class SearchField:
    def __init__(self, config: dict, dialog: Dialog):
        self.dialog = dialog
        self.id: str = config.get("DBFieldName", "")
        self.name: str = config.get("DlgLabel", self.id)
        self.length: int = config.get("Length", -1)
        self.type: str | None = config.get("DWFieldType")
        self.endpoints = structs.Endpoints(config)

    def values(self) -> list[Any]:
        if "simpleSelectList" in self.endpoints:
            result = self.dialog.client.conn.get_json(self.endpoints["simpleSelectList"])
            return result.get("Value", [])
        return []

    def __str__(self) -> str:
        if self.length > 0:
            return f"Field '{self.name}' [{self.id}, {self.type}({self.length})]"
        else:
            return f"Field '{self.name}' [{self.id}, {self.type}]"


class ConditionParser:
    def __init__(self, dialog: SearchDialog):
        self.fields_by_name: dict[str, SearchField] = {}
        self.fields_by_id: dict[str, SearchField] = {}
        for field in dialog.fields.values():
            self.fields_by_name[utils.name_key(field.name)] = field
            self.fields_by_id[utils.name_key(field.id)] = field

    @staticmethod
    def convert_field_value(value: Any, quote: QuoteMode = QuoteMode.NONE) -> str:
        if value is None:
            return "EMPTY()"
        if isinstance(value, date):
            return value.isoformat()
        return utils.quote_value(str(value), _QUOTE_CHARS[quote])

    def field_by_name(self, name: str) -> SearchField:
        iname = utils.name_key(name)
        if iname in self.fields_by_id:
            field = self.fields_by_id[iname]
        elif iname in self.fields_by_name:
            field = self.fields_by_name[iname]
        else:
            raise errors.SearchConditionError(f"Unknown field: {name}")
        return field

    def _term(
        self,
        name: str,
        value: types.SearchValueT | Sequence[types.SearchValueT],
        quote: QuoteMode = QuoteMode.NONE,
    ) -> tuple[str, list[str | None]]:
        field = self.field_by_name(name)
        converted: list[str | None]
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            if len(value) == 2 and (value[0] is None or value[1] is None):
                # Open-ended range: keep None as None so JSON serialises it
                # as null (DocuWare expects null for open range bounds).
                converted = [
                    self.convert_field_value(v, quote) if v is not None else None
                    for v in value
                ]
            else:
                converted = [self.convert_field_value(v, quote) for v in value]
        else:
            converted = [self.convert_field_value(value, quote)]
        return field.id, converted

    def parse_list(
        self,
        conditions: Iterable[str],
    ) -> list[tuple[str, list[str | None]]]:
        return [self._term(*parser.parse_search_condition(c)) for c in conditions]

    def parse_dict(
        self,
        conditions: Mapping[str, types.SearchValueT | Sequence[types.SearchValueT]],
        quote: QuoteMode = QuoteMode.PARTIAL,
    ) -> list[tuple[str, list[str | None]]]:
        return [self._term(k, v, quote) for k, v in conditions.items()]

    def parse(
        self,
        conditions: types.SearchConditionsT,
        quote: QuoteMode = QuoteMode.PARTIAL,
    ) -> list[tuple[str, list[str | None]]]:
        if isinstance(conditions, str):
            return self.parse_list([conditions])
        elif isinstance(conditions, Mapping):
            return self.parse_dict(conditions, quote)
        else:
            return self.parse_list(conditions)


class SearchQuery:
    def __init__(self, config: dict, dialog: SearchDialog):
        self.dialog = dialog
        self.force_refresh = config.get("ForceRefresh", False)
        self.exclude_system_fields = config.get("ExcludeSystemFields", False)
        self.include_suggestions = config.get("IncludeSuggestions", False)
        self.expression = config.get("Expression", "")
        self.endpoints = structs.Endpoints(config)
        # self.fields = {f:dialog.fields.get(f) for f in config.get("Fields", [])}
        self.cond_parser = ConditionParser(self.dialog)

    @property
    def conn(self) -> Connection:
        return self.dialog.client.conn

    _DIRECTION_MAP: ClassVar[dict[str, str]] = {
        "asc": "Asc",
        "ascending": "Asc",
        "desc": "Desc",
        "descending": "Desc",
        "default": "Default",
    }

    def _build_sort_order(self, order_by: types.OrderByT) -> list[dict[str, str]]:
        """Resolve field names and normalise directions for SortOrder body element."""
        result: list[dict[str, str]] = []
        for field_name, direction in order_by:
            field = self.cond_parser.field_by_name(field_name)
            key = (direction or "asc").strip().lower()
            if key not in self._DIRECTION_MAP:
                raise errors.SearchConditionError(
                    f"Invalid sort direction: {direction!r} (allowed: asc, desc, default)",
                )
            result.append({"Field": field.id, "Direction": self._DIRECTION_MAP[key]})
        return result

    def search(
        self,
        conditions: types.SearchConditionsT,
        operation: str | Operation | None = None,
        order_by: types.OrderByT | None = None,
        quote: QuoteMode = QuoteMode.PARTIAL,
    ) -> SearchResult:
        terms = self.cond_parser.parse(conditions, quote=quote)
        if operation is None:
            op = Operation.AND.value
        elif isinstance(operation, Operation):
            op = operation.value
        else:
            try:
                op = Operation(operation.strip().capitalize()).value
            except ValueError:
                raise errors.SearchConditionError(
                    f"Invalid operation: {operation!r} (allowed: and, or)",
                ) from None
        data: dict[str, Any] = {
            "Condition": [{"DBName": k, "Value": v} for k, v in terms],
            "Operation": op,
        }
        if order_by:
            # Multi-field sort is only honoured when passed in the JSON body —
            # the sortOrder query parameter silently truncates to one field.
            data["SortOrder"] = self._build_sort_order(order_by)
        query = {"fields": ",".join([t[0] for t in terms])}
        path = self.conn.make_path(self.endpoints["dialogExpression"], query=query)
        result = self.conn.post_json(path, json=data)
        return SearchResult(result, self)

    def __str__(self) -> str:
        return f"{self.__class__.__name__} [{self.dialog.id}]"


class SearchResult:
    """Paginated search result iterator.

    Note: SearchResult is a single-use iterator. Once exhausted it cannot be
    restarted. This is intentional: the result pages are fetched lazily from
    the server and re-iteration would require a new search request.
    """

    def __init__(self, config: dict, query: SearchQuery):
        self.query = query
        self.count: int = config.get("Count", {}).get("Value", 0)
        self.endpoints = structs.Endpoints(config)
        self.items = self._items(config)

    def _items(self, config: dict) -> Iterator[SearchResultItem]:
        return (SearchResultItem(item, self) for item in config.get("Items", []))

    def __iter__(self) -> Iterator[SearchResultItem]:
        return self

    def __next__(self) -> SearchResultItem:
        while (item := next(self.items, None)) is None:
            if "next" in self.endpoints:
                result = self.query.dialog.client.conn.get_json(self.endpoints["next"])
                self.endpoints = structs.Endpoints(result)
                self.items = self._items(result)
            else:
                raise StopIteration
        return item

    def __str__(self) -> str:
        return f"{self.__class__.__name__} [{self.count}]"


class SearchResultItem:
    def __init__(self, config: dict, result: SearchResult):
        self.result = result
        self.id: int = config.get("Id", -1)  # default of the XSD
        self.fields = [fields.FieldValue.from_config(f) for f in config.get("Fields", [])]
        self.content_type: str | None = config.get("ContentType")
        self.title: str | None = config.get("Title")
        self.file_cabinet_id: str | None = config.get("FileCabinetId")
        self.endpoints = structs.Endpoints(config)
        self._document: document.Document | None = None

    def thumbnail(self) -> tuple[bytes, str, str]:
        dw = self.result.query.dialog.client
        return dw.conn.get_bytes(self.endpoints["thumbnail"])

    @property
    def document(self) -> document.Document:
        if self._document is None:
            dw = self.result.query.dialog.client
            config = dw.conn.get_json(self.endpoints["self"])
            self._document = document.Document(
                config,
                self.result.query.dialog.file_cabinet,
            )
        return self._document

    def __str__(self) -> str:
        return f"{self.__class__.__name__} '{self.title}' [{self.content_type}]"
