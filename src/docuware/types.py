from __future__ import annotations

import enum
from typing import (
    Any,
    Dict,
    Generator,
    Iterator,
    List,
    Literal,
    Optional,
    Protocol,
    Sequence,
    Tuple,
    TypeVar,
    Union,
    overload,
)

import httpx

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
    def authenticate(self, conn: ConnectionP) -> httpx.Client: ...

    def login(self, conn: ConnectionP) -> None: ...

    def logoff(self, conn: ConnectionP) -> None: ...


class ConnectionP(Protocol):
    authenticator: Optional[AuthenticatorP]
    session: httpx.Client
    base_url: str
    verify_certificate: bool = True

    def close(self) -> None: ...

    def make_path(self, path: str, query: Dict[str, str]) -> str: ...

    def make_url(self, path: str, query: Optional[Dict[str, str]] = None) -> str: ...

    def post(
        self,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Union[Dict[str, Any], str, bytes]] = None,
        files: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, str]] = None,
    ) -> httpx.Response: ...

    def post_json(
        self,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Union[Dict[str, Any], str, bytes]] = None,
    ) -> Any: ...

    def post_text(
        self,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Union[Dict[str, Any], str, bytes]] = None,
    ) -> str: ...

    def put(
        self,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, str]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Union[Dict[str, Any], str, bytes]] = None,
    ) -> httpx.Response: ...

    def put_json(
        self,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, str]] = None,
        json: Optional[Dict[str, Any]] = None,
        data: Optional[Union[Dict[str, Any], str, bytes]] = None,
    ) -> Any: ...

    def get(
        self,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, str]] = None,
    ) -> httpx.Response: ...

    def get_json(self, path: str, headers: Optional[Dict[str, str]] = None) -> Any: ...

    def get_text(self, path: str, headers: Optional[Dict[str, str]] = None) -> str: ...

    def delete(
        self,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, str]] = None,
    ) -> httpx.Response: ...

    def get_bytes(
        self,
        path: str,
        mime_type: Optional[str] = None,
        params: Optional[Dict[str, str]] = None,
    ) -> Tuple[bytes, str, str]: ...


class DocuwareClientP(Protocol):
    conn: ConnectionP
    version: Optional[str]

    @property
    def organizations(self) -> Iterator[OrganizationP]: ...

    def organization(
        self,
        key: str,
        *,
        required: bool = False,
    ) -> Optional[OrganizationP]: ...

    def login(
        self,
        username: Optional[str] = None,
        password: Optional[str] = None,
        organization: Optional[str] = None,
    ) -> DocuwareClientP: ...

    def logoff(self) -> None: ...

    def close(self) -> None: ...


ConfigItemT = List[Dict[str, str]]
ConfigT = Union[Dict[str, ConfigItemT], cidict.CaseInsensitiveDict[ConfigItemT]]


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

    def as_dict(self, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, str]: ...

    def make_db_name(self) -> str: ...

    def add_to_group(self, group: GroupP) -> bool: ...

    def remove_from_group(self, group: GroupP) -> bool: ...


class UsersP(Protocol):
    def __init__(self, organization: OrganizationP): ...

    def __iter__(self) -> Generator[UserP, None, None]: ...

    def __getitem__(self, key: str) -> UserP: ...

    def get(self, key: str, default: Optional[UserP] = None) -> Optional[UserP]: ...

    def add(self, user: UserP, password: Optional[str] = None) -> Optional[UserP]: ...


class GroupP(IdNameP, Protocol):
    @staticmethod
    def from_response(response: Dict, organization: OrganizationP) -> GroupP: ...

    @property
    def users(self) -> Generator[UserP, None, None]: ...

    def add_user(self, user: UserP) -> bool: ...

    def remove_user(self, user: UserP) -> bool: ...


class GroupsP(Protocol):
    def __init__(self, organization: OrganizationP): ...

    def __iter__(self) -> Generator[GroupP, None, None]: ...

    def __getitem__(self, key: str) -> GroupP: ...

    def get(self, key: str, default: Optional[GroupP] = None) -> Optional[GroupP]: ...


class OrganizationP(IdNameP, Protocol):
    @property
    def client(self) -> DocuwareClientP: ...
    @property
    def endpoints(self) -> EndpointsP: ...

    @property
    def conn(self) -> ConnectionP: ...

    @property
    def all_cabinets(self) -> List[FileCabinetP]: ...

    @property
    def file_cabinets(self) -> List[FileCabinetP]: ...

    @overload
    def file_cabinet(self, key: str, *, required: Literal[True]) -> FileCabinetP: ...

    @overload
    def file_cabinet(
        self,
        key: str,
        *,
        required: Literal[False] = False,
    ) -> Optional[FileCabinetP]: ...

    def file_cabinet(
        self,
        key: str,
        *,
        required: bool = False,
    ) -> Optional[FileCabinetP]: ...

    @property
    def baskets(self) -> List[FileCabinetP]: ...

    @overload
    def basket(self, key: str, *, required: Literal[True]) -> FileCabinetP: ...

    @overload
    def basket(
        self,
        key: str,
        *,
        required: Literal[False] = False,
    ) -> Optional[FileCabinetP]: ...

    def basket(
        self,
        key: str,
        *,
        required: bool = False,
    ) -> Optional[FileCabinetP]: ...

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
    ) -> Optional[DialogP]: ...

    def dialog(self, key: str, *, required: bool = False) -> Optional[DialogP]: ...

    @overload
    def search_dialog(
        self,
        key: Optional[str] = None,
        *,
        required: Literal[True],
    ) -> SearchDialogP: ...

    @overload
    def search_dialog(
        self,
        key: Optional[str] = None,
        *,
        required: Literal[False] = False,
    ) -> Optional[SearchDialogP]: ...

    def search_dialog(
        self,
        key: Optional[str] = None,
        *,
        required: bool = False,
    ) -> Optional[SearchDialogP]: ...

    def create_document(
        self,
        fields: Optional[Dict[str, Any]] = None,
    ) -> DocumentP: ...

    def get_document(self, doc_id: Union[str, int]) -> DocumentP: ...


class SearchFieldP(IdNameP, Protocol):
    @property
    def dialog(self) -> DialogP: ...

    length: int
    type: Optional[str]

    def values(self) -> List[Any]: ...


class DialogP(IdNameP, Protocol):
    client: DocuwareClientP

    @staticmethod
    def from_config(config: Dict, file_cabinet: FileCabinetP) -> DialogP: ...

    @property
    def fields(self) -> Dict[str, SearchFieldP]: ...


SearchConditionsT = Union[
    str,
    List[str],
    Tuple[str],
    Dict[str, Union[str, List[Optional[str]]]],
]

# (field_name_or_id, direction) — direction is "asc" | "desc" | "default" (case-insensitive)
OrderByT = Sequence[Tuple[str, str]]


class SearchDialogP(DialogP, Protocol):
    @property
    def fields(self) -> Dict[str, SearchFieldP]: ...

    def search(
        self,
        conditions: SearchConditionsT,
        operation: Optional[Union[str, Operation]] = None,
        order_by: Optional[OrderByT] = None,
        quote: QuoteMode = QuoteMode.PARTIAL,
    ) -> SearchResultP: ...


class SearchResultP(Protocol):
    count: int

    def __iter__(self) -> Iterator[SearchResultItemP]: ...


class SearchResultItemP(Protocol):
    def thumbnail(self) -> Tuple[bytes, str, str]: ...

    @property
    def id(self) -> Optional[Any]: ...

    @property
    def title(self) -> Optional[str]: ...

    @property
    def content_type(self) -> Optional[str]: ...

    @property
    def file_cabinet_id(self) -> Optional[str]: ...

    @property
    def document(self) -> DocumentP: ...

    @property
    def fields(self) -> Sequence[FieldValueP]: ...


class DocumentP(Protocol):
    @property
    def id(self) -> Optional[str]: ...
    @id.setter
    def id(self, value: Optional[str]) -> None: ...
    @property
    def title(self) -> Optional[str]: ...
    @property
    def attachments(self) -> Sequence[DocumentAttachmentP]: ...
    @property
    def fields(self) -> Sequence[FieldValueP]: ...

    def update(self, fields: Dict[str, Any]) -> DocumentP: ...

    def upload_attachment(self, file: Union[Any, str]) -> DocumentAttachmentP: ...

    def download(self, keep_annotations: bool = True) -> Tuple[bytes, str, str]: ...


class DocumentAttachmentP(IdNameP, Protocol):
    @property
    def document(self) -> DocumentP: ...
    @property
    def content_type(self) -> Optional[str]: ...
    @property
    def filename(self) -> Optional[str]: ...

    def download(self, keep_annotations: bool = False) -> Tuple[bytes, str, str]: ...
    def delete(self) -> None: ...


class FieldValueP(IdNameP, Protocol):
    value: Any
    content_type: Optional[str]
    read_only: bool
    internal: bool


class MyTasksP(Protocol): ...
