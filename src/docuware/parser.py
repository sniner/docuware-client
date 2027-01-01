from __future__ import annotations

import collections
import enum
from email.message import Message
from email.utils import collapse_rfc2231_value
from typing import List, Optional, Tuple

from docuware import errors


class CharReader:
    def __init__(self, text: str):
        self.text = text
        self._itext = iter(text)
        self._unget_buffer = collections.deque()

    def getch(self) -> Optional[str]:
        if self._unget_buffer:
            return self._unget_buffer.popleft()
        else:
            return next(self._itext, None)

    def ungetch(self, char: Optional[str]) -> None:
        if char is not None:
            self._unget_buffer.append(char)

    def peekch(self) -> Optional[str]:
        ch = self.getch()
        self.ungetch(ch)
        return ch

    def __repr__(self) -> str:
        return f"CharReader({repr(self.text)})"


class _SCState(enum.IntEnum):
    FIELD_START = 0
    FIELD = 1
    AFTER_FIELD = 2
    VALUE_START = 10
    VALUE = 11
    QUOTED_VALUE = 20
    AFTER_VALUE = 30


def content_disposition_filename(header: str) -> Optional[str]:
    """Return the filename of a Content-Disposition header value, or None.

    DocuWare sends the name twice: ``filename`` with non-ASCII characters replaced
    by underscores, and ``filename*`` (RFC 6266) with the real name.
    """
    # Not EmailMessage.get_filename(): it returns the replacement if both are present.
    message = Message()
    message["Content-Disposition"] = header
    params = message.get_params([], "content-disposition")
    values = [value for key, value in params if key.casefold() == "filename"]
    if not values:
        return None
    # An encoded filename* is a (charset, language, value) tuple
    encoded = [value for value in values if isinstance(value, tuple)]
    # The opening quote is left over if the closing one is missing
    return collapse_rfc2231_value((encoded or values)[0]).lstrip('"')


def parse_search_condition(text: str) -> Tuple[str, List[str]]:
    r"""
    Parser for search conditions. Examples:
        fieldname=keyword
        fieldname=keyword1,keyword2
        fieldname="keyword"
        fieldname="keyword 1","keyword 2"
        fieldname="say \"hello\""
    Backslashes are kept, because DocuWare expects parentheses, quotes and backslashes
    in a value to be escaped.
    :param text: Search condition text.
    :return: Tuple of fieldname and list of keywords.
    """

    state = _SCState.FIELD_START
    value = ""
    fieldname = ""
    keywords = []
    reader = CharReader(text or "")

    while True:
        ch = reader.getch()
        if state == _SCState.FIELD_START:
            if ch is None:
                break
            elif ch.isspace():
                pass
            else:
                reader.ungetch(ch)
                value = ""
                state = _SCState.FIELD
        elif state == _SCState.FIELD:
            if ch is None:
                fieldname = value
                break
            elif ch == "=" or ch.isspace():
                reader.ungetch(ch)
                fieldname = value
                state = _SCState.AFTER_FIELD
            else:
                value += ch
        elif state == _SCState.AFTER_FIELD:
            if ch is None:
                break
            elif ch.isspace():
                pass
            elif ch == "=":
                state = _SCState.VALUE_START
            else:
                raise errors.SearchConditionError(
                    f"Invalid search condition {text!r}: unexpected character {ch!r}",
                )
        elif state == _SCState.VALUE_START:
            value = ""
            if ch is None:
                break
            elif ch.isspace():
                pass
            elif ch == '"':
                state = _SCState.QUOTED_VALUE
            else:
                reader.ungetch(ch)
                state = _SCState.VALUE
        elif state == _SCState.VALUE:
            if ch is None or ch == ",":
                value = value.rstrip()
                state = _SCState.AFTER_VALUE
            else:
                value += ch
        elif state == _SCState.QUOTED_VALUE:
            if ch is None or ch == '"':
                # unexpected end or closing quote
                state = _SCState.AFTER_VALUE
            elif ch == "\\":
                value += ch + (reader.getch() or "")
            else:
                value += ch
        elif state == _SCState.AFTER_VALUE:
            if value:
                keywords.append(value)
            if ch is None:
                break
            else:
                reader.ungetch(ch)
                state = _SCState.VALUE_START

    return fieldname, keywords
