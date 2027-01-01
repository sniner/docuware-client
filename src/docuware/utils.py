from __future__ import annotations

import json
import os
import pathlib
import secrets
import re
import tempfile
import unicodedata
from datetime import date, datetime
from typing import Any, Optional, Union

from docuware import errors

# .NET JSON date format: /Date(<msec>)/ with optional sign and informational
# UTC offset, e.g. /Date(-86400000)/ or /Date(1700000000000+0200)/. The msec
# value is always milliseconds since the Unix epoch in UTC; the offset only
# describes the original display timezone and carries no extra information.
DATE_PATTERN = re.compile(r"/Date\((-?\d+)(?:[+-]\d{4})?\)/")


def quote_value(s: str, chars: frozenset) -> str:
    """Idempotently escape special characters in a DocuWare search value.

    Already-escaped sequences (backslash followed by any character) are passed
    through unchanged, so calling this function on an already-escaped string is
    safe and produces the same result.

    :param s: The value string to escape.
    :param chars: Set of characters to escape with a backslash.
    :return: The escaped string.
    """
    if not chars:
        return s
    result = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            # Already-escaped sequence: pass both characters through unchanged
            result.append(ch)
            result.append(s[i + 1])
            i += 2
        elif ch in chars:
            result.append("\\")
            result.append(ch)
            i += 1
        else:
            result.append(ch)
            i += 1
    return "".join(result)


def nfc(text: str) -> str:
    """Return ``text`` in Unicode form NFC, where an umlaut is a single character.

    Windows and Linux users type NFC, filenames from macOS are often NFD. DocuWare
    stores either form as it is, so both have to be converted before comparing.
    """
    return unicodedata.normalize("NFC", text)


def name_key(text: str) -> str:
    """Return a key that ignores case and Unicode form, for comparing names."""
    return nfc(nfc(text).casefold())


def safe_str(value: Any) -> str:
    """Generate a string whose value contains only printable characters.
    This means that control characters, among others, are removed."""
    return "".join(ch for ch in str(value) if ch.isprintable())


def _parse_timestamp(value: Optional[str]) -> Optional[datetime]:
    """Parse DocuWare /Date(msec)/ into datetime (local time), or None."""
    if not value:
        return None
    if m := DATE_PATTERN.match(str(value)):
        msec = int(m[1])
        if msec > 0:
            try:
                return datetime.fromtimestamp(msec / 1000)
            except (OverflowError, OSError, ValueError):
                return None
        # Zero or negative timestamps (1970-01-01 or earlier) are DocuWare's way
        # of storing "no date" or corrupted pre-1970 entries; treat as missing.
        return None
    raise errors.DataError(f"Value must be formatted like '/Date(...)/', found '{value}'")


def datetime_from_string(
    value: Optional[str],
    auto_date: bool = False,
) -> Union[date, datetime, None]:
    """
    NB: Dates earlier than 1970 and later than 2038 break the code, and not just
    for the document with the incorrect date entry, but also for all remaining
    documents in that search dialog. By returning None, we can easily identify
    those corrupted documents and inform the owner so they can be fixed. For
    example: 3023-01-01
    """
    dt = _parse_timestamp(value)
    if dt is None:
        return None
    if auto_date and not any([dt.hour, dt.minute, dt.second, dt.microsecond]):
        return dt.date()
    return dt


def date_from_string(value: Optional[str]) -> Optional[date]:
    """
    NB: Dates earlier than 1970 and later than 2038 break the code, and not just
    for the document with the incorrect date entry, but also for all remaining
    documents in that search dialog. By returning None, we can easily identify
    those corrupted documents and inform the owner so they can be fixed. For
    example: 3023-01-01
    """
    dt = _parse_timestamp(value)
    return dt.date() if dt is not None else None


def datetime_to_string(value: datetime) -> str:
    return f"/Date({int(value.timestamp() * 1000)})/"


def date_to_string(value: date) -> str:
    return datetime_to_string(datetime(value.year, value.month, value.day))


def sanitize_filename(name: Optional[str], default: str = "unknown.bin") -> str:
    """Reduce a possibly hostile filename to a safe basename.

    Filenames received from a server (e.g. via Content-Disposition) may
    contain path separators or traversal sequences. Only the final path
    component is kept, so the result can safely be joined with a target
    directory. Windows separators and drive prefixes are handled as well.
    The result is in Unicode form NFC.
    """
    if not name:
        return default
    base = pathlib.PureWindowsPath(name).name
    if base in ("", ".", ".."):
        return default
    return nfc(base)


UNIQUE_FILENAME_LIMIT: int = 1000


def unique_filename(path: Union[str, pathlib.Path]) -> pathlib.Path:
    """
    Make a filename unique. If the file already exists, a "(1)" will be appended to the
    filename. If that file already exists, a "(2)" will be appended instead. And so on,
    until the filename is unique. There is a hard limit of 1000 checks, after that an
    InternalError exception will be raised.
    """
    path = pathlib.Path(path)
    stem = path.parent / path.stem
    suffix = path.suffix
    n = 0
    candidate = path
    while candidate.exists():
        n += 1
        if n > UNIQUE_FILENAME_LIMIT:
            raise errors.InternalError(
                f"Unable to create file {path}: too many duplicates",
            )
        candidate = pathlib.Path(f"{stem}({n}){suffix}")
    return candidate


def default_credentials_file() -> pathlib.Path:
    local_path = pathlib.Path(".credentials")
    if local_path.exists():
        return local_path
    xdg_env = os.environ.get("XDG_CONFIG_HOME")
    xdg_config = pathlib.Path(xdg_env) if xdg_env else None
    if xdg_config is None:
        xdg_default = pathlib.Path.home() / ".config"
        if xdg_default.is_dir():
            xdg_config = xdg_default
    if xdg_config is not None:
        return xdg_config / "docuware-client" / ".credentials"
    return pathlib.Path.home() / ".docuware-client.cred"


def write_binary_file(blob: bytes, path: Union[str, pathlib.Path]) -> pathlib.Path:
    path = unique_filename(path)
    with open(path, "wb") as f:
        f.write(blob)
    return path


def atomic_json_write(
    path: Union[str, pathlib.Path],
    data: Any,
    *,
    mode: int = 0o600,
    indent: Optional[int] = None,
) -> None:
    """Write ``data`` as JSON to ``path`` atomically.

    Writes to a temporary file in the same directory, fsyncs, ``chmod``s
    to ``mode`` (default 0o600 — sensitive material), then ``os.replace``s
    over the destination. A crash mid-write therefore cannot leave a
    half-written file at ``path``; the previous content remains intact.

    The parent directory is created if it does not exist.
    """
    path = pathlib.Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)

    fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def random_password(length: int = 16) -> str:
    charset = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.,;:-_/+="
    return "".join(secrets.choice(charset) for _ in range(length))
