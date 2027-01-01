from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal
from typing import Any, Literal, TypeVar, overload

from docuware import cidict, errors, types, utils

T = TypeVar("T")


class Endpoints(cidict.CaseInsensitiveDict[str]):
    def __init__(self, config: types.ConfigT):
        super().__init__()
        for link in config.get("Links") or []:
            self[link["rel"]] = link["href"]


EMPTY_ENDPOINT_TABLE = Endpoints(config={})


class ResourcePattern:
    def __init__(self, config: dict[str, str] | cidict.CaseInsensitiveDict[str]):
        self.name = config.get("Name") or "UndefinedResourcePattern"
        self.pattern = config.get("UriPattern") or ""
        self._fields = None

    @property
    def fields(self) -> list[str]:
        if self._fields is None:
            self._fields = re.findall(r"\{(\w+)\}", self.pattern)
        return self._fields

    def apply(
        self,
        data: dict[str, str] | cidict.CaseInsensitiveDict[str],
        strict: bool = False,
    ) -> str:
        s = self.pattern
        for name, value in data.items():
            # re.escape the key and replace via callable so that regex
            # metacharacters in keys and backslashes in values stay literal.
            s, n = re.subn(
                "\\{" + re.escape(name) + "\\}",
                lambda _match, value=value: value,
                s,
                flags=re.IGNORECASE,
            )
            if strict and n <= 0:
                raise errors.InternalError(
                    f"Key '{name}' not found in pattern '{self.pattern}'",
                )
        if strict:
            f = re.findall(r"\{(\w+)\}", s)
            if f:
                raise errors.InternalError(
                    f"Pattern '{self.pattern}' incomplete, missing fields: {', '.join(f)}",
                )
        return s

    def __lt__(self, other: object):
        if isinstance(other, ResourcePattern):
            return self.name < other.name
        return NotImplemented

    def __str__(self) -> str:
        return f"Resource {self.name} = '{self.pattern}'"


class Resources(cidict.CaseInsensitiveDict[ResourcePattern]):
    def __init__(self, config: dict | cidict.CaseInsensitiveDict):
        super().__init__()
        for rc in config.get("Resources") or []:
            r = ResourcePattern(rc)
            self[r.name] = r


EMPTY_RESOURCE_TABLE = Resources(config={})


def python_to_dw_field(value: Any) -> tuple[str, Any]:
    """Map a Python value to a DocuWare field type name and serialized value.

    Returns a tuple of (type_name, serialized_value) where type_name is the
    DocuWare field type string (e.g. "String", "Int", "Bool", "Decimal", "DateTime",
    "Keywords" for a list or tuple)
    and serialized_value is the value ready for JSON serialization.
    Note: bool must be checked before int since bool is a subclass of int.
    """
    if isinstance(value, bool):
        return "Bool", value
    if isinstance(value, int):
        return "Int", value
    if isinstance(value, float):
        return "Decimal", value
    if isinstance(value, Decimal):
        # As a string, a float could change the amount; "f" avoids forms like 1E+2
        return "Decimal", format(value, "f")
    if isinstance(value, (list, tuple)):
        # $type has to be the first key. Otherwise the server stores the JSON text
        # of the whole object as a single keyword.
        keywords = [str(v) for v in value]
        return "Keywords", {"$type": "DocumentIndexFieldKeywords", "Keyword": keywords}
    if hasattr(value, "isoformat"):  # datetime or date
        return "DateTime", value.isoformat()
    return "String", value


@overload
def first_item_by_id_or_name(
    items: Iterable[T],
    key: str,
    *,
    default: None = None,
    required: Literal[True],
) -> T: ...


@overload
def first_item_by_id_or_name(
    items: Iterable[T],
    key: str,
    *,
    default: T,
    required: bool = False,
) -> T: ...


@overload
def first_item_by_id_or_name(
    items: Iterable[T],
    key: str,
    *,
    default: None = None,
    required: bool = False,
) -> T | None: ...


def first_item_by_id_or_name(
    items: Iterable[T],
    key: str,
    *,
    default: T | None = None,
    required: bool = False,
) -> T | None:
    name = utils.name_key(key)
    for item in items:
        i_id = getattr(item, "id", None)
        i_name = getattr(item, "name", None)
        if (i_id is not None and i_id == key) or (
            i_name is not None and utils.name_key(i_name) == name
        ):
            return item
    if required:
        raise KeyError(key)
    else:
        return default


@overload
def first_item_by_class(
    items: Iterable[T],
    cls: type,
    *,
    default: None = None,
    required: Literal[True],
) -> T: ...


@overload
def first_item_by_class(
    items: Iterable[T],
    cls: type,
    *,
    default: T,
    required: bool = False,
) -> T: ...


@overload
def first_item_by_class(
    items: Iterable[T],
    cls: type,
    *,
    default: None = None,
    required: bool = False,
) -> T | None: ...


def first_item_by_class(
    items: Iterable[T],
    cls: type,
    *,
    default: T | None = None,
    required: bool = False,
) -> T | None:
    for item in items:
        if isinstance(item, cls):
            return item
    if required:
        raise KeyError(cls.__name__)
    else:
        return default
