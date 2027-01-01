from __future__ import annotations

import json
import os
import pathlib
import re
import secrets
import tempfile
import unicodedata
from datetime import UTC, date, datetime, timezone
from typing import Any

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
    """Return ``value`` as printable text on one line.

    Line breaks and tabs become spaces, other control characters are removed.
    """
    text = re.sub(r"\r\n|[\r\n\t]", " ", str(value))
    return "".join(ch for ch in text if ch.isprintable())


def _parse_timestamp(value: str | None, tz: timezone | None = None) -> datetime | None:
    """Parse DocuWare /Date(msec)/ into a datetime in ``tz`` (default: local time).

    Zero and negative timestamps (1970-01-01 or earlier) are DocuWare's way of storing
    "no date", or corrupted entries. They give None, like values out of range.
    """
    if not value:
        return None
    m = DATE_PATTERN.match(str(value))
    if not m:
        raise errors.DataError(
            f"Value must be formatted like '/Date(...)/', found '{value}'",
        )
    msec = int(m[1])
    if msec <= 0:
        return None
    try:
        return datetime.fromtimestamp(msec / 1000, tz)
    except (OverflowError, OSError, ValueError):
        return None


def datetime_from_string(
    value: str | None,
    auto_date: bool = False,
) -> date | datetime | None:
    """Parse a DocuWare timestamp into local time without a time zone.

    Returns None for a missing date. One document with a corrupted date would
    otherwise make a whole search result unusable.
    """
    dt = _parse_timestamp(value)
    if dt is None:
        return None
    if auto_date and not any([dt.hour, dt.minute, dt.second, dt.microsecond]):
        return dt.date()
    return dt


def date_from_string(value: str | None) -> date | None:
    """Parse the value of a date field, None for a missing date.

    DocuWare sends a date as midnight UTC, whatever the time zone of the server is.
    """
    dt = _parse_timestamp(value, UTC)
    return dt.date() if dt is not None else None


def datetime_to_string(value: datetime) -> str:
    return f"/Date({int(value.timestamp() * 1000)})/"


def date_to_string(value: date) -> str:
    midnight = datetime(value.year, value.month, value.day, tzinfo=UTC)
    return datetime_to_string(midnight)


def sanitize_filename(name: str | None, default: str = "unknown.bin") -> str:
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


def unique_filename(path: str | pathlib.Path) -> pathlib.Path:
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
    while os.path.lexists(candidate):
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


def write_binary_file(blob: bytes, path: str | pathlib.Path) -> pathlib.Path:
    while True:
        candidate = unique_filename(path)
        try:
            # "x": another process may have created the file since the check
            with open(candidate, "xb") as f:
                f.write(blob)
        except FileExistsError:
            continue
        return candidate


def atomic_json_write(
    path: str | pathlib.Path,
    data: Any,
    *,
    mode: int = 0o600,
    indent: int | None = None,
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
