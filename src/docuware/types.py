from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any, NamedTuple, Protocol

import httpx2

from docuware import cidict


class Operation(enum.Enum):
    """Logical operator that combines multiple search conditions."""

    AND = "And"
    """All conditions must match (default)."""

    OR = "Or"
    """At least one condition must match."""


class Download(NamedTuple):
    """A downloaded file. Can be unpacked: ``data, content_type, filename = ...``"""

    data: bytes
    content_type: str
    """Value of the ``Content-Type`` header, may contain parameters such as a charset."""
    filename: str
    """Name without directories, safe to use for a local file."""


class QuoteMode(enum.Enum):
    """Controls automatic escaping of DocuWare search metacharacters in field values.

    When using the dict form of :meth:`SearchDialog.search`, field values may
    contain characters that DocuWare interprets as query operators (e.g. ``(``,
    ``)``, ``"``, ``*``, ``?``).  ``QuoteMode`` selects which characters are
    automatically escaped with a backslash before the query is sent to the API.

    The escaping is **idempotent**: values that already contain backslash-escaped
    sequences (e.g. ``\\(`` from an earlier workaround) are left unchanged.
    """

    NONE = "none"
    """No automatic escaping."""

    PARTIAL = "partial"
    """Escape ``(``, ``)`` and ``"`` only.  Wildcard characters ``*`` and ``?`` are
    preserved so they can still be used for pattern matching.  This is the
    default."""

    ALL = "all"
    """Escape ``(``, ``)``, ``*``, and ``?``.  Use this when wildcard
    characters must be treated as literals."""


class AuthenticatorP(Protocol):
    def authenticate(self, conn: ConnectionP) -> httpx2.Client: ...

    def login(self, conn: ConnectionP) -> None: ...

    def logoff(self, conn: ConnectionP) -> None: ...


class ConnectionP(Protocol):
    authenticator: AuthenticatorP | None
    session: httpx2.Client
    base_url: str
    verify_certificate: bool = True

    def close(self) -> None: ...

    def make_path(self, path: str, query: dict[str, str]) -> str: ...

    def make_url(self, path: str, query: dict[str, str] | None = None) -> str: ...

    def post(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
        files: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx2.Response: ...

    def post_json(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
        params: dict[str, str] | None = None,
    ) -> Any: ...

    def post_text(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
        params: dict[str, str] | None = None,
    ) -> str: ...

    def put(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
    ) -> httpx2.Response: ...

    def put_json(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
    ) -> Any: ...

    def put_text(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
    ) -> str: ...

    def get(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx2.Response: ...

    def get_json(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> Any: ...

    def get_text(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> str: ...

    def delete(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx2.Response: ...

    def get_bytes(
        self,
        path: str,
        mime_type: str | None = None,
        params: dict[str, str] | None = None,
    ) -> Download: ...

    def post_bytes(
        self,
        path: str,
        mime_type: str | None = None,
        json: dict[str, Any] | None = None,
    ) -> Download: ...


ConfigItemT = list[dict[str, str]]
ConfigT = dict[str, ConfigItemT] | cidict.CaseInsensitiveDict[ConfigItemT]

SearchValueT = str | int | float | Decimal | date | None
"""A value to search for. ``None`` finds empty fields."""

SearchConditionsT = (
    str | Sequence[str] | Mapping[str, SearchValueT | Sequence[SearchValueT]]
)
"""``"FIELD=value"``, several of these, or a dict of fields and values.

Two values are a range, in which ``None`` leaves one end open.
"""

OrderByT = Sequence[tuple[str, str]]
"""Pairs of field name or ID and direction: ``asc``, ``desc`` or ``default``."""
