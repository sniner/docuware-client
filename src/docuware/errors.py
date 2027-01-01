from __future__ import annotations

import contextlib
import functools
from collections.abc import Iterator

import httpx2

__all__ = [
    "AccountError",
    "ApiError",
    "ConnectionFailedError",
    "DataError",
    "DocuwareClientException",
    "InternalError",
    "OAuthDiscoveryError",
    "ResourceError",
    "ResourceNotFoundError",
    "SearchConditionError",
    "TokenRequestError",
    "UserOrGroupError",
]


class DocuwareClientException(Exception):
    def __init__(
        self,
        *args,
        url: str | None = None,
        status_code: int | None = None,
        server_message: str | None = None,
    ):
        super().__init__(*args)
        self.url = url
        self.status_code = status_code
        self.server_message = server_message

    def __str__(self) -> str:
        if self.url:
            return f"[{self.url}] {super().__str__()}"
        else:
            return super().__str__()


class AccountError(DocuwareClientException):
    pass


class DataError(DocuwareClientException):
    pass


class InternalError(DocuwareClientException):
    pass


class RenewalNotPossibleError(AccountError):
    """The access token was rejected and there is nothing to get a new one with."""


class ApiError(DocuwareClientException):
    pass


class SearchConditionError(ApiError, ValueError):
    """A search condition is malformed or names an unknown field.

    Also a ValueError, which malformed condition strings used to raise.
    """


class ResourceError(ApiError):
    pass


class ResourceNotFoundError(ResourceError):
    pass


class TokenRequestError(ResourceError, httpx2.HTTPStatusError):
    """The identity service answered a token request with an unexpected status.

    Also an httpx2.HTTPStatusError, which these requests used to raise.
    """

    def __init__(self, cause: httpx2.HTTPStatusError):
        status_code = cause.response.status_code
        message = f"Token request failed: HTTP {status_code}"
        httpx2.HTTPStatusError.__init__(
            self,
            message,
            request=cause.request,
            response=cause.response,
        )
        self.url = None
        self.status_code = status_code
        self.server_message = None


class ConnectionFailedError(DocuwareClientException, httpx2.TransportError):
    """No usable answer from the server: unreachable, connection lost, or timeout.

    Also an instance of the httpx2 exception that caused it, for example
    httpx2.ConnectTimeout, so handlers for httpx2 exceptions keep working.
    """


@functools.cache
def _connection_failed_class(
    cause: type[httpx2.TransportError],
) -> type[ConnectionFailedError]:
    if issubclass(ConnectionFailedError, cause):
        return ConnectionFailedError
    return type(
        "ConnectionFailedError",
        (ConnectionFailedError, cause),
        {"__module__": __name__},
    )


@contextlib.contextmanager
def translate_transport_errors(url: str) -> Iterator[None]:
    """Raise :class:`ConnectionFailedError` instead of httpx2.TransportError."""
    try:
        yield
    except httpx2.TransportError as exc:
        error = _connection_failed_class(type(exc))(
            str(exc) or type(exc).__name__,
            url=url,
        )
        with contextlib.suppress(RuntimeError):  # raised if exc has no request
            error.request = exc.request
        raise error from exc


class OAuthDiscoveryError(DocuwareClientException, RuntimeError):
    """OAuth2 endpoint discovery failed.

    Also subclasses RuntimeError because the discovery helpers in
    :mod:`docuware.oauth` historically raised plain RuntimeError; existing
    ``except RuntimeError`` handlers keep working.
    """


class UserOrGroupError(ApiError):
    pass
