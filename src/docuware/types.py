from __future__ import annotations

import enum
from collections.abc import Generator, Iterator, Sequence
from typing import (
    Any,
    Literal,
    Protocol,
    TypeVar,
    overload,
)

import httpx2

from docuware import cidict


class Operation(enum.Enum):
    """Logical operator that combines multiple search conditions."""

    AND = "And"
    """All conditions must match (default)."""

    OR = "Or"
    """At least one condition must match."""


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


class IdP(Protocol):
    @property
    def id(self) -> str: ...
    @id.setter
    def id(self, value: str) -> None: ...


class IdNameP(IdP, Protocol):
    @property
    def name(self) -> str: ...
    @name.setter
    def name(self, value: str) -> None: ...


IdNameT = TypeVar("IdNameT", bound="IdNameP")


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
    ) -> Any: ...

    def post_text(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | str | bytes | None = None,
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

    def get(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx2.Response: ...

    def get_json(self, path: str, headers: dict[str, str] | None = None) -> Any: ...

    def get_text(self, path: str, headers: dict[str, str] | None = None) -> str: ...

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
    ) -> tuple[bytes, str, str]: ...


class DocuwareClientP(Protocol):
    conn: ConnectionP
    version: str | None

    @property
    def organizations(self) -> Iterator[OrganizationP]: ...

    def organization(
        self,
        key: str,
        *,
        required: bool = False,
    ) -> OrganizationP | None: ...

    def login(
        self,
        username: str | None = None,
        password: str | None = None,
        organization: str | None = None,
    ) -> DocuwareClientP: ...

    def logoff(self) -> None: ...

    def close(self) -> None: ...


ConfigItemT = list[dict[str, str]]
ConfigT = dict[str, ConfigItemT] | cidict.CaseInsensitiveDict[ConfigItemT]


class EndpointsP(Protocol):
    def __init__(self, config: ConfigT) -> None: ...

    def __getitem__(self, key: str) -> str: ...

    def __setitem__(self, key: str, value: str) -> None: ...

    def __delitem__(self, key: str) -> None: ...

    def __iter__(self) -> Iterator[str]: ...

    def __len__(self) -> int: ...


class UserP(IdNameP, Protocol):
    @property
    def active(self) -> bool: ...

    @active.setter
    def active(self, state: bool) -> None: ...

    def as_dict(self, overrides: dict[str, Any] | None = None) -> dict[str, str]: ...

    def make_db_name(self) -> str: ...

    def add_to_group(self, group: GroupP) -> bool: ...

    def remove_from_group(self, group: GroupP) -> bool: ...


class UsersP(Protocol):
    def __init__(self, organization: OrganizationP): ...

    def __iter__(self) -> Iterator[UserP]: ...

    def __getitem__(self, key: str) -> UserP: ...

    def get(self, key: str, default: UserP | None = None) -> UserP | None: ...

    def add(self, user: UserP, password: str | None = None) -> UserP | None: ...


class GroupP(IdNameP, Protocol):
    @staticmethod
    def from_response(response: dict, organization: OrganizationP) -> GroupP: ...

    @property
    def users(self) -> Generator[UserP, None, None]: ...

    def add_user(self, user: UserP) -> bool: ...

    def remove_user(self, user: UserP) -> bool: ...


class GroupsP(Protocol):
    def __init__(self, organization: OrganizationP): ...

    def __iter__(self) -> Iterator[GroupP]: ...

    def __getitem__(self, key: str) -> GroupP: ...

    def get(self, key: str, default: GroupP | None = None) -> GroupP | None: ...


class OrganizationP(IdNameP, Protocol):
    @property
    def client(self) -> DocuwareClientP: ...
    @property
    def endpoints(self) -> EndpointsP: ...

    @property
    def conn(self) -> ConnectionP: ...

    @property
    def all_cabinets(self) -> list[FileCabinetP]: ...

    @property
    def file_cabinets(self) -> list[FileCabinetP]: ...

    @overload
    def file_cabinet(self, key: str, *, required: Literal[True]) -> FileCabinetP: ...

    @overload
    def file_cabinet(
        self,
        key: str,
        *,
        required: Literal[False] = False,
    ) -> FileCabinetP | None: ...

    def file_cabinet(
        self,
        key: str,
        *,
        required: bool = False,
    ) -> FileCabinetP | None: ...

    @property
    def baskets(self) -> list[FileCabinetP]: ...

    @overload
    def basket(self, key: str, *, required: Literal[True]) -> FileCabinetP: ...

    @overload
    def basket(
        self,
        key: str,
        *,
        required: Literal[False] = False,
    ) -> FileCabinetP | None: ...

    def basket(
        self,
        key: str,
        *,
        required: bool = False,
    ) -> FileCabinetP | None: ...

    @property
    def info(self) -> cidict.CaseInsensitiveDict: ...

    @property
    def my_tasks(self) -> Sequence: ...

    @property
    def users(self) -> UsersP: ...

    @property
    def groups(self) -> GroupsP: ...


class FileCabinetP(IdNameP, Protocol):
    @property
    def is_basket(self) -> bool: ...

    @property
    def organization(self) -> OrganizationP: ...

    @property
    def dialogs(self) -> Sequence[DialogP]: ...

    @overload
    def dialog(self, key: str, *, required: Literal[True]) -> DialogP: ...

    @overload
    def dialog(
        self,
        key: str,
        *,
        required: Literal[False] = False,
    ) -> DialogP | None: ...

    def dialog(self, key: str, *, required: bool = False) -> DialogP | None: ...

    @overload
    def search_dialog(
        self,
        key: str | None = None,
        *,
        required: Literal[True],
    ) -> SearchDialogP: ...

    @overload
    def search_dialog(
        self,
        key: str | None = None,
        *,
        required: Literal[False] = False,
    ) -> SearchDialogP | None: ...

    def search_dialog(
        self,
        key: str | None = None,
        *,
        required: bool = False,
    ) -> SearchDialogP | None: ...

    def create_document(
        self,
        fields: dict[str, Any] | None = None,
    ) -> DocumentP: ...

    def get_document(self, doc_id: str | int) -> DocumentP: ...


class SearchFieldP(IdNameP, Protocol):
    @property
    def dialog(self) -> DialogP: ...

    length: int
    type: str | None

    def values(self) -> list[Any]: ...


class DialogP(IdNameP, Protocol):
    client: DocuwareClientP

    @staticmethod
    def from_config(config: dict, file_cabinet: FileCabinetP) -> DialogP: ...

    @property
    def fields(self) -> dict[str, SearchFieldP]: ...


SearchConditionsT = str | list[str] | tuple[str] | dict[str, str | list[str | None]]

# (field_name_or_id, direction) — direction is "asc" | "desc" | "default" (case-insensitive)
OrderByT = Sequence[tuple[str, str]]


class SearchDialogP(DialogP, Protocol):
    @property
    def fields(self) -> dict[str, SearchFieldP]: ...

    def search(
        self,
        conditions: SearchConditionsT,
        operation: str | Operation | None = None,
        order_by: OrderByT | None = None,
        quote: QuoteMode = QuoteMode.PARTIAL,
    ) -> SearchResultP: ...


class SearchResultP(Protocol):
    count: int

    def __iter__(self) -> Iterator[SearchResultItemP]: ...


class SearchResultItemP(Protocol):
    def thumbnail(self) -> tuple[bytes, str, str]: ...

    @property
    def id(self) -> Any | None: ...

    @property
    def title(self) -> str | None: ...

    @property
    def content_type(self) -> str | None: ...

    @property
    def file_cabinet_id(self) -> str | None: ...

    @property
    def document(self) -> DocumentP: ...

    @property
    def fields(self) -> Sequence[FieldValueP]: ...


class DocumentP(Protocol):
    @property
    def id(self) -> str | None: ...
    @id.setter
    def id(self, value: str | None) -> None: ...
    @property
    def title(self) -> str | None: ...
    @property
    def attachments(self) -> Sequence[DocumentAttachmentP]: ...
    @property
    def fields(self) -> Sequence[FieldValueP]: ...

    def update(self, fields: dict[str, Any]) -> DocumentP: ...

    def upload_attachment(self, file: Any | str) -> DocumentAttachmentP: ...

    def download(self, keep_annotations: bool = True) -> tuple[bytes, str, str]: ...


class DocumentAttachmentP(IdNameP, Protocol):
    @property
    def document(self) -> DocumentP: ...
    @property
    def content_type(self) -> str | None: ...
    @property
    def filename(self) -> str | None: ...

    def download(self, keep_annotations: bool = False) -> tuple[bytes, str, str]: ...
    def delete(self) -> None: ...


class FieldValueP(IdNameP, Protocol):
    value: Any
    content_type: str | None
    read_only: bool
    internal: bool


class MyTasksP(Protocol): ...
