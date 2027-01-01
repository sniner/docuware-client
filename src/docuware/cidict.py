"""
Case-insensitive dictionary.
"""

from __future__ import annotations

from collections.abc import (
    Generator,
    Iterator,
    MutableMapping,
)
from typing import (
    Any,
    Generic,
    TypeVar,
)

VT = TypeVar("VT")
T = TypeVar("T")


class CaseInsensitiveDict(MutableMapping[str, VT], Generic[VT]):
    def __init__(self, initial_values: Any = None, **kwargs: VT) -> None:
        self._items: dict[str, tuple[str, VT]] = {}
        if initial_values is not None:
            if isinstance(initial_values, (dict, CaseInsensitiveDict)):
                for key, value in initial_values.items():
                    self[key] = value
            elif isinstance(initial_values, (list, tuple)):
                for key, value in initial_values:
                    self[key] = value
            else:
                raise TypeError("Unsupported type for initial_values")
        for key, value in kwargs.items():
            self[key] = value

    @staticmethod
    def _strip_case(key: Any) -> str:
        return str(key).casefold()

    def __contains__(self, key: Any) -> bool:
        return self._strip_case(key) in self._items

    def __getitem__(self, key: str) -> VT:
        try:
            return self._items[self._strip_case(key)][1]
        except KeyError:
            raise KeyError(key) from None

    def __setitem__(self, key: str, value: VT) -> None:
        self._items[self._strip_case(key)] = (key, value)

    def __iter__(self) -> Iterator[str]:
        return (item[0] for item in self._items.values())

    def __delitem__(self, key: str) -> None:
        del self._items[self._strip_case(key)]

    def __len__(self) -> int:
        return len(self._items)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, CaseInsensitiveDict):
            return NotImplemented
        return dict(self.case_insensitive_items()) == dict(other.case_insensitive_items())

    def case_insensitive_items(self) -> Generator[tuple[str, VT], None, None]:
        return ((k, v[1]) for (k, v) in self._items.items())

    def copy(self) -> CaseInsensitiveDict[VT]:
        return CaseInsensitiveDict(list(self._items.values()))

    def __repr__(self) -> str:
        return str(dict(self.items()))
