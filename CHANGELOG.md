# Changelog

All notable changes to this project will be documented in this file.
See [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.10.0] - 2027-01-02

### Breaking changes

- **Python 3.11** is the minimum version. Python 3.9 and 3.10 no longer receive security
  updates. With an older Python, pip keeps installing 0.9.1
- **`httpx2` replaces `httpx`**: [httpx2](https://github.com/pydantic/httpx2) continues httpx,
  which sees little maintenance. Both have the same API, but their classes are different ones,
  so ``except httpx.HTTPError`` no longer catches errors of this library. What to change:
  - Code that catches ``httpx`` exceptions, uses ``conn.session`` or passes ``httpx`` objects
    to this library: replace ``import httpx`` with ``import httpx2``. Code that only catches
    ``DocuwareClientException`` needs no change
  - Logging: the loggers are named ``httpx2`` and ``httpcore2``
- **TLS certificates** are checked against the certificate store of the operating system, no
  longer against the list of the ``certifi`` package. A server with a certificate from a
  company CA works without ``verify_certificate=False`` if the system trusts that CA. Minimal
  container images need the system's CA certificates installed (package ``ca-certificates``).
  ``SSL_CERT_FILE`` and ``SSL_CERT_DIR`` are still used if set
- **Type annotations** name the real classes. The protocols in ``docuware.types`` are removed,
  except ``AuthenticatorP`` and ``ConnectionP``. This only affects code that imports them: drop
  the ``P`` and import the class from ``docuware``, for example ``docuware.SearchDialog`` instead
  of ``docuware.types.SearchDialogP``. ``EndpointsP`` is now ``docuware.structs.Endpoints``
- **`connect()`** does not save a login whose password comes only from ``DW_PASSWORD``, so that
  the password does not end up in a file. To save it, pass it as ``password=`` or use
  ``dw-client login``
- **`Users.add()`** requires a password. Without one it used a random password that nobody could
  find out. To get the same, pass ``docuware.random_password()`` and keep the value
- **`client.organizations`, `user.groups` and `group.users`** are lists. They were generators, which
  are empty when used a second time. Loops need no change. Replace ``next(client.organizations)``
  with ``client.organizations[0]``

### Added

- **`Dialog`, `SearchField`, `SearchResult`, `SearchResultItem`, `FieldValue`, `Users` and
  `Groups`** can be imported from ``docuware``, for use in annotations
- **Downloads and thumbnails** have names for their values: ``data``, ``content_type`` and
  ``filename``. Unpacking them as a tuple still works. The class is ``docuware.Download``
- **`User.activate()` and `User.deactivate()`**
- **`MissingLinkError`**: the server does not offer a function, or the client is not logged in.
  Previously this was a ``KeyError`` with nothing but a name. It still is a ``KeyError`` as well
- **`RenewalNotPossibleError`**, an ``AccountError``: the access token was rejected and there is no
  refresh token to get a new one with

### Removed

- **`Organization.my_tasks`** and the module ``docuware.tasks``. The property never worked, it always
  raised ``NotImplementedError``
- **`utils.datetime_from_string()`** has no parameter ``auto_date`` any more, and
  ``structs.first_item_by_class()`` is gone. The library did not use them
- **`FieldValue.TYPE_TABLE`**, an internal table

### Deprecated

- **Setting `User.active`**: use ``activate()`` or ``deactivate()``. The assignment sends a request and
  can fail, which is not visible in the code. Reading ``active`` stays
- **`OAuth2Authenticator`, `connect_with_tokens()` and `TokenStore`**, deprecated since 0.8.0, will be
  removed in 0.11.0. Use ``PasswordGrantAuthenticator``, ``connect()`` with a ``TokenAuthenticator``
  and ``CredentialStore``

### Changed

- **`TokenAuthenticator`** without a refresh token or token endpoint: an expired access token
  raises ``AccountError`` saying what is missing. Previously the error was about the
  connection or the refresh token
- **`SearchDialog.search()`** accepts any sequence or mapping as conditions, not only ``list``,
  ``tuple`` and ``dict``
- **`dw-client`**: error messages begin with ``ERROR:`` in all commands and name the command that
  helps, for example to list the file cabinets. ``--help`` describes each command
- **`dw-client update`** without fields is an error with exit code 1. Previously it printed a
  message and the exit code was 0

### Fixed

- **`Document.download_all()`** works. The server answered every call with error 405. The result is a
  DocuWare export file (``.dwx``), a ZIP archive with the files and XML metadata
- **`Document.download()`, `download_all()` and `thumbnail()`** work on a document that was just
  created with ``create_document()``. Previously it had to be loaded again first
- **Date fields** no longer depend on the time zone of the computer. West of Greenwich they were
  one day early
- **Attachments with annotations** are PDF files and are now named so, ``letter.pdf`` instead of
  ``letter.docx``
- **Missing rights**: the error is the message of the server, also if the token cannot be
  refreshed. Previously it was "cannot refresh"
- **`connect()`** closes the connection if the login fails
- **`SearchDialog`** with an incomplete configuration raises the same ``InternalError`` on each
  call, not an empty ``AssertionError`` from the second call on
- **`DW_TIMEOUT`** is read when connecting, no longer on import. An invalid value raises
  ``DataError``; previously ``import docuware`` failed
- **Downloads** no longer overwrite a file that another program creates at the same moment
- **`ControlFile`**: ``Decimal`` values become numeric fields, and line breaks become spaces.
  Previously the words on both sides were joined
- **`dw-client create`** checks the fields and the file before it connects. Previously it created
  a document without the file if the file did not exist, and skipped arguments that are not
  ``FIELDNAME=VALUE`` with a warning. ``update`` skipped them as well
- **Type checkers** no longer report errors for documented calls such as
  ``item.document.delete()``, ``attachment.text()`` or a search with dates
- **`Document.id`** is annotated as ``int``, as in the XSD of the platform. The annotation was
  ``str``
- **`DocumentAttachment`**: the annotations no longer promise a ``name``, which never existed.
  The name of the file is ``filename``
- **`organization()`, `file_cabinet()`, `dialog()` and similar** with ``required=True`` are
  annotated as never returning ``None``

## [0.9.1] - 2027-01-01

### Added

- **`ConnectionFailedError`**: the server is unreachable, the connection was lost, or a
  request timed out. Previously the ``httpx`` exception reached the caller, and ``dw-client``
  could print a traceback. The new exception is also an instance of that ``httpx`` exception,
  so existing handlers keep working. If the server is unreachable while ``connect()`` looks
  for the login endpoint, the exception is still ``OAuthDiscoveryError``
- **`TokenRequestError`**: the identity service answered a token request with an unexpected
  status. It is also an ``httpx.HTTPStatusError``

### Changed

- **`verify_certificate=False`** in ``connect()`` now also covers the browser login and the
  token refresh. Previously these followed only the authenticator's own ``verify`` argument
- **`organization`** in ``connect()``, ``DW_ORG`` and ``dw-client login --organization`` are
  checked after the login: ``AccountError`` if the user has no access to that organization.
  Previously the value had no effect, so a wrong one in an existing credentials file is
  reported now
- **`username` and `password`** passed to ``connect()`` win over a ``credential_store`` with
  another login method, and replace its content after the login. Previously they were ignored
  and the connection used the stored login
- **`Authenticator.add_store()`**: a second call replaces the store of the first one.
  Previously it had no effect

### Fixed

- **PKCE login** with ``connect(authenticator=PkceAuthenticator(...), credential_store=...)``
  reuses the stored tokens instead of opening the browser on every start. The browser opens
  again when the server no longer accepts them
- **`TokenAuthenticator`** with a ``credential_store`` continues with the stored tokens when
  the application passes the same initial tokens again. Previously every start went back to
  the initial tokens, which are no longer valid after the first refresh
- **Token refresh** with several threads: threads whose requests are rejected at the same time
  share one refresh. Previously each of them used the same refresh token, and DocuWare could
  revoke the login
- **URLs without a scheme**, such as ``acme.docuware.cloud`` or ``acme``, work in ``connect()``
  and ``DocuwareClient``. Previously the login succeeded and the first request after it failed
- **`dw-client login --url`** no longer converts the URL to lower case, which broke URLs
  that contain ``/DocuWare/Platform``
- **Token refresh** after a restart no longer fails with a certificate error when
  ``connect()`` was called with ``verify_certificate=False``
- **`on_token_refresh`** together with a ``credential_store``: refreshed tokens are saved
  to the store before the callback runs. Previously the callback disabled saving, and the
  next start used a refresh token that was no longer valid
- **PKCE login** respects ``callback_timeout`` and receives the callback even if the browser
  keeps an unused connection open. The page shown after a rejected login no longer says
  "Login complete"
- **Umlauts in filenames** of downloaded documents are kept. Previously ``Document.download()``
  returned ``Gr__e.pdf`` for ``Größe.pdf``
- **Names with umlauts** of file cabinets, dialogs, fields, users and groups are found in both
  Unicode forms. Previously a name copied from a macOS filename (NFD) was not found although
  it looked the same
- **Filenames** are converted to Unicode form NFC on upload and download, as Windows uses it.
  Field values are not changed
- **Keyword fields** can be written with a list: ``doc.update({"TAGS": ["a", "b"]})``. Previously
  the list was stored as a single keyword containing JSON text. An empty list clears the field
- **`Decimal`** values can be written. Previously they raised ``TypeError``
- **`Document.update()`** refreshes ``doc.fields``. Previously they kept the old values
- **Search conditions** as strings keep escaped characters at the start of a value and in
  quotes, e.g. ``F=\(Foo\)`` or ``F="Invoice \(incoming\)"``. Previously the backslash was
  removed there and DocuWare rejected the search or looked for something else
- **Quotation marks** in the dict form of a search are escaped: ``dlg.search({"NAME": 'say "x"'})``.
  Previously DocuWare rejected the search with HTTP 422
- **Malformed search conditions** raise ``SearchConditionError``, which is a ``ValueError`` as
  well. Previously they raised a plain ``ValueError``
- **`DocumentAttachment.download()`** returns a sanitized filename, as ``Document.download()``
  has done since 0.9.0
- **`normalize_docuware_url()`** handles ``https://host/DocuWare``, ``localhost`` and hosts
  with a port such as ``localhost:8080``

## [0.9.0] - 2026-07-04

### Breaking changes

- **OAuth discovery failures** during password and client-credentials login now raise
  ``OAuthDiscoveryError`` instead of ``ResourceError``, consistent with the PKCE flow.
  Code that catches ``ResourceError`` (or ``ApiError``) specifically around ``connect()``
  no longer sees these failures — catch ``OAuthDiscoveryError`` or the common base class
  ``DocuwareClientException`` instead

### Added

- **`docuware.Document`**, **`DocumentAttachment`**, **`StoreDialog`**, **`TaskListDialog`**
  and **`ResultListDialog`** are now importable from the top-level package, e.g. for type
  annotations
- **`sanitize_filename()`** utility: reduce a server-supplied filename to a safe basename

### Changed

- **Download filenames** from ``Content-Disposition`` are sanitized to a plain basename;
  a malicious server can no longer steer downloads outside the target directory via path
  separators or traversal sequences in the filename
- **404 handling**: all HTTP verbs now raise ``ResourceNotFoundError`` for HTTP 404
  (previously only ``get_bytes()``); it remains a subclass of ``ResourceError``, so
  existing handlers keep working
- **`SearchDialog.search()`** validates the ``operation`` argument: strings are
  normalized case-insensitively ("or" → "Or"), invalid values raise
  ``SearchConditionError`` instead of being sent to the server
- **Auth errors** during login include the server's error message and accept any 2xx
  status (previously only 200)
- **`dw-client login`** prompts for the password when ``--username`` is given without
  ``--password`` (and no ``DW_PASSWORD`` env), so the password does not appear in the
  process list or shell history
- **`dw-client`** without a subcommand prints usage and exits with 2 instead of logging
  in and doing nothing

### Fixed

- **`Connection.get_bytes()`** no longer raises a spurious content-length error when the
  server delivers a compressed (e.g. gzip) response
- **`Organization.info`** no longer raises ``KeyError`` when ``AdditionalInfo`` omits
  ``CompanyNames`` or ``AddressLines``
- **`ControlFile.add_field()`** now applies ``digits`` and date/datetime formatting also
  when ``field_type`` is given explicitly (previously only with automatic type detection)
- **PKCE login** binds the callback server directly instead of probing for a free port
  first, closing a race where another process could grab the port in between

## [0.8.2] - 2026-06-10

### Added

- **`OAuthDiscoveryError`**: OAuth2 endpoint discovery failures are now part of the
  library's exception hierarchy. The class also subclasses ``RuntimeError``, so
  existing ``except RuntimeError`` handlers keep working

### Changed

- **`ResourceNotFoundError`** is now a subclass of ``ResourceError`` (previously a
  sibling). ``Connection.get_bytes()`` raises it only for HTTP 404; other failure
  statuses raise ``ResourceError``, so server errors no longer look like missing
  documents
- **`connect_with_tokens()`** now emits a ``DeprecationWarning`` (deprecated since
  0.8.0 — use ``connect(authenticator=TokenAuthenticator(...))``)
- **`dw-client search`** reports a missing file cabinet, a cabinet without search
  dialog, and missing conditions to stderr and exits with 1 instead of silently
  succeeding. The search now uses the cabinet's default search dialog

### Fixed

- **Date parsing**: ``/Date(...)/`` values with negative timestamps (pre-1970) or a
  UTC offset suffix no longer raise ``DataError`` — negative timestamps are treated
  as missing, so one corrupted date entry cannot abort iteration over the remaining
  documents of a search result
- **Upload retry**: after re-authentication on 401/403, file streams are rewound
  before the request is retried. Previously the retry silently uploaded an empty
  body when a token expired mid-upload; streams that cannot be rewound are no
  longer retried at all
- **`User.active` / `Users.add()`**: HTTP failures now surface as
  ``UserOrGroupError``. ``Users.add()`` no longer swallows every exception and
  returns ``None``, so callers can tell a server error from a missing user
- **Search conditions**: tuple values (e.g. open ranges as ``(value, None)``) are
  now accepted everywhere lists are
- **Field values**: ``"Item": null`` in keyword fields and structured values in
  numeric fields no longer crash; they yield ``None`` or a ``DataError``
- **`Document.upload_attachment()`** raises ``InternalError`` when the new section
  cannot be identified instead of returning the last attachment, which could be a
  different upload's section

### Removed

- **`dw-client tasks`**: the command was unreachable (its argument parser was never
  registered) and the underlying API has never worked

## [0.8.1] - 2026-05-13

### Added

- **`Authenticator.add_store(store, **options)`**: wire token-rotation
  persistence onto an authenticator without going through ``connect()``.
  Extra kwargs are merged into the bundle on every save — typically
  ``url=...`` so the stored bundle stays self-contained
- **`examples/credential_store_sqlite.py`**: reference subclass showing
  ``CredentialStore`` against SQLite with atomic UPSERT and a tenant key
  column

### Changed

- **README "Direct client construction"** now describes the actual
  manual-pipeline use case (custom refresh callback, custom browser
  opener, explicit login step) instead of the misleading password-flow
  example
- **`DocuwareClient.login()`** docstring clarifies that the primary use
  case is executing a pre-configured authenticator; the password kwargs
  are a backwards-compat fallback

### Fixed

- **PKCE setup docs** now document DocuWare's fixed-port redirect URI
  constraint so callers know to pin ``redirect_port`` in App
  Registration setups

## [0.8.0] - 2026-05-12

### Added

- **`CredentialStore`** ABC and **`JsonFileCredentialStore`** reference
  implementation: one unified adapter for persisting any of the four
  OAuth2 auth flows. ``JsonFileCredentialStore`` is the library default
  (atomic writes, mode 0o600, parent-dir creation) — most callers no
  longer need a custom adapter
- **`PasswordGrantAuthenticator`**: renamed-and-clarified
  ``OAuth2Authenticator``. Now identifies its grant type explicitly
- **`ClientCredentialsAuthenticator`**: new fourth auth flow (RFC 6749
  §4.4) for service-to-service authentication — backend jobs, ETL
  pipelines, scheduled tasks, MCP servers. No browser, no user, no
  refresh tokens; the library re-acquires the access token from the
  stored ``(client_id, client_secret)`` on 401/403
- **`PkceAuthenticator`**: new authenticator that bundles the full PKCE
  Authorization Code flow — local callback server, browser launch, state
  validation, code exchange, refresh-token rotation. Supports public
  clients (native apps) and confidential clients (web apps with
  ``client_secret``). User-supplied ``on_browser_open`` hook makes it
  usable in headless / CI environments. Reduces the previous
  example-boilerplate from ~130 lines to ~5 in caller code
- **`connect(authenticator=..., credential_store=...)`**: unified entry
  point for all four auth flows. ``connect_with_tokens()`` becomes a
  thin wrapper. Token-rotating authenticators are auto-wired so rotated
  tokens persist on every refresh without explicit callback plumbing
- **`Authenticator.to_bundle()` / `from_bundle()`**: every authenticator
  serializes to / reconstructs from a credential bundle keyed by
  ``method``. Lets ``connect(credential_store=store)`` reconstruct the
  right flow automatically on the next process start
- **`docs/oauth2-setup.md`**: complete DocuWare App Registration guide
  for all three app types (Native, Web Application, Service /
  Trusted Application) — including troubleshooting

### Changed

- **`.credentials` file schema** now carries an optional ``method`` field
  discriminator (``"password"``, ``"client_credentials"``, ``"pkce"``,
  ``"token"``). Files without ``method`` are treated as ``"password"``,
  so ``docuware-mcp`` and existing setups keep working unchanged
- **`examples/oauth2_login.py`** and **`examples/oauth2_webapp.py`**:
  drastically shrunk (~297 → ~48 lines) by moving the boilerplate
  into ``PkceAuthenticator``
- **`TokenAuthenticator.on_token_refresh`** now receives the full
  credential bundle (via ``to_bundle()``) instead of the raw token
  response dict. Consumers that only persist ``access_token`` /
  ``refresh_token`` keep working; consumers that read other token-response
  fields (e.g. ``expires_in``) need to source those elsewhere

### Deprecated

- **`OAuth2Authenticator`** — alias for ``PasswordGrantAuthenticator``;
  emits ``DeprecationWarning`` on instantiation. The old name was
  misleading because all four authenticators are OAuth2
- **`TokenStore`** — alias for ``CredentialStore``; emits
  ``DeprecationWarning`` when subclassed. Existing subclasses keep
  working

### Migration

```python
# 0.7.x — manual PKCE boilerplate, ~130 lines copied from examples
client = connect_with_tokens(
    url, access_token, refresh_token, token_endpoint, client_id, token_store=...
)

# 0.8.0 — five-line equivalent
client = connect(
    url="acme.docuware.cloud",
    authenticator=PkceAuthenticator(client_id="..."),
    credential_store=JsonFileCredentialStore(),
)
```

Existing ``connect(credentials_file=...)`` and ``connect_with_tokens(...)``
keep working without changes — the new APIs are additive.

## [0.7.14] - 2026-05-12

### Added

- **`TokenStore`** abstract base class: adapter interface for loading and
  persisting OAuth2 token bundles across process restarts. Required for any
  long-running PKCE-based application — DocuWare rotates refresh tokens on
  every refresh and revokes the entire token family on reuse (RFC 6749 §10.4),
  so the rotated tokens must be persisted every time. A concrete
  `JsonFileTokenStore` reference implementation is shown in
  `examples/oauth2_login.py`
- **`connect_with_tokens(token_store=...)`**: opt-in parameter that wires a
  `TokenStore` into the refresh callback automatically. Loads initial tokens
  from the store, falls back to explicit `access_token` / `refresh_token`
  arguments as a bootstrap seed (saved immediately), and persists rotated
  tokens after every refresh
- **`atomic_json_write()`**: utility for crash-safe JSON file writes (temp +
  fsync + chmod + rename), used by both the credentials-file save path and
  `JsonFileTokenStore`

### Changed

- **Credentials file write** in `connect()` is now atomic via
  `atomic_json_write()`. A crash mid-write can no longer leave the file
  half-written

## [0.7.13] - 2026-05-12

### Fixed

- **`TextShot` dropped tabular content**: DocuWare emits invoice line items and other
  detected tables as a `TableZone` (container of cells, each cell wrapping a
  `TextZone`-shaped block). The parser previously only accepted top-level `TextZone`
  items, so callers saw header and footer text but nothing in between — a single
  test invoice grew from ~940 to ~2330 chars after the fix. `TableZone` is now a
  first-class zone type, its words flow into `TextShot.text` / `.words()` in reading
  order, and the structured `TableZone.cells` (each a `TextZone`) is exposed for
  callers that need layout information

## [0.7.12] - 2026-05-12

### Added

- **`SearchDialog.search(order_by=...)`**: sort search results server-side by one or more
  fields. Accepts a list of `(field, direction)` tuples, e.g.
  `order_by=[("Belegdatum", "desc"), ("Bestellnummer", "asc")]`. Field names can be the
  DB-name (`BELEGDATUM`) or the display label (`Belegdatum`). Directions are case-insensitive:
  `asc`, `desc`, `default`. Especially useful for MCP-style "give me the latest X" queries
  that would otherwise need to load all hits and sort client-side
- **CLI `--order-by`**: `dw-client search ... --order-by FIELD[:asc|desc]`, repeatable for
  multi-field sort

### Changed

- **Search request path**: all searches now go through DocuWare's `DialogExpression`
  endpoint directly. The previous two-step `DialogExpressionLink` → result-URL → GET
  is removed, saving one HTTP roundtrip per search. No API change for callers

## [0.7.11] - 2026-05-11

### Added

- **`DocumentAttachment.textshot()` / `.text()`**: retrieve the OCR full-text of
  a document section. `textshot()` returns a `TextShot` object that mirrors the
  DocuWare `intellix:DocumentContent` schema (pages, zones, lines, words with
  coordinates), `text()` is a shortcut for the flat plain-text view. Useful for
  passing document content to downstream consumers like search indexers or LLMs
- **`SearchResultItem.id`**: document id is now exposed directly on search result
  items, mirroring `Document.id`. Avoids the previous workarounds (walking
  `item.fields` for `DWDOCID` or parsing `endpoints["self"]`) and removes the
  need to trigger the lazy `item.document` fetch just to read the id

## [0.7.10] - 2026-04-07

### Fixed

- **Search with open-ended ranges**: `None` bounds in range conditions (e.g.
  `{"DOCDATE": [date(2023, 1, 1), None]}`) are now correctly preserved as JSON `null`,
  so DocuWare returns the expected results instead of silently matching nothing
- **Type annotations**: fixed type inconsistencies in `ConditionParser` and related
  methods that caused type checker errors with strict tools like basedpyright

### Changed

- **README**: added examples for open-ended range searches using `None`

## [0.7.9] - 2026-03-25

### Added

- **`normalize_docuware_url()`**: expand bare tenant names (`"acme"`), hostnames
  (`"acme.docuware.cloud"`), or full URLs to the canonical Platform URL
- **`generate_pkce()`**: generate a PKCE code_verifier / code_challenge (S256) pair
- **`build_authorization_url()`**: build the OAuth2 authorization redirect URL with PKCE
  parameters
- **`DW_OAUTH_SCOPES`**: constant with the standard DocuWare OAuth2 scopes
- **`OAuthEndpoints`**: NamedTuple returned by `discover_oauth_endpoints()` with
  `authorization_endpoint`, `token_endpoint`, and `identity_service_url`

### Breaking changes

- **`discover_oauth_endpoints()`** now returns a 3-element `OAuthEndpoints` NamedTuple
  instead of a 2-tuple. Existing `a, b = discover_oauth_endpoints(...)` must become
  `a, b, _ = ...` or use named field access (`endpoints.authorization_endpoint`).
  The function also accepts short tenant names and hostnames now (via `normalize_docuware_url`)

## [0.7.8] - 2026-03-23

### Added

- **`exchange_pkce_code()`**: new optional `client_secret` parameter for confidential clients
  (web applications registered in DocuWare). Public clients (native/SPA) are unaffected —
  the parameter defaults to empty and is omitted from the token request
- **`examples/oauth2_webapp.py`**: complete example for the web application login flow
  (Authorization Code + client_secret + PKCE)

## [0.7.7] - 2026-03-21

### Fixed

- **`Users[key]`** and **`Groups[key]`**: lookup by name or ID now correctly raises `KeyError`
  when the key is not found, instead of silently returning `None`
- **HTTP methods**: `post()`, `put()`, `get()`, `delete()`, and `get_bytes()` now accept any 2xx
  status code as success, not just 200 — compatible with APIs returning 201 Created or 204 No
  Content
- **`Document.upload_attachment()`**: response parsing now uses case-insensitive JSON keys,
  consistent with the rest of the library

### Changed

- **`ConnectionP.delete()` protocol**: now declares the `params` parameter, matching the
  actual implementation

## [0.7.6] - 2026-03-21

### Added

- **`DocuwareClient`** and **`Connection`** are now context managers — use `with connect(...) as client:`
  to ensure the session is closed and the user is logged off on exit
- **`DocuwareClient.close()`** and **`Connection.close()`**: explicit close methods for non-`with`
  usage
- **`DocuwareClient`** constructor now accepts an `authenticator` parameter, allowing a pre-built
  authenticator to be injected instead of always going through `login()`
- **`DocuwareClient.login()`** returns `self`, enabling chained construction:
  `DocuwareClient(url).login(username, password)`

### Changed

- **`DocuwareClient.login()`**: `username` and `password` are now optional (default `None`);
  when an authenticator was already injected via the constructor, `login()` uses it directly
  without creating a new one
- **`random_password()`** now uses `secrets.choice()` instead of `random.choices()` for
  cryptographically secure password generation

## [0.7.5] - 2026-03-17

### Added

- **`connect()`** and **`connect_with_tokens()`** now accept a `timeout` parameter (seconds) to
  override the request timeout per connection
- **`DW_TIMEOUT` environment variable**: sets the default timeout for all connections;
  falls back to 30 s if not set (previously httpx's 5 s default)

## [0.7.4] - 2026-03-16

### Added

- **`connect_with_tokens()`**: new entry point for applications that obtain OAuth2 tokens
  externally (e.g. via PKCE). Accepts an access token and a refresh token; the client
  refreshes automatically on 401/403. An optional `on_token_refresh` callback lets callers
  persist rotated tokens
- **`TokenAuthenticator`**: the authenticator backing `connect_with_tokens()`, also available
  directly for custom connection setups
- **`docuware.oauth`** module — two helpers for implementing the Authorization Code + PKCE flow:
  - **`discover_oauth_endpoints()`**: resolves the authorization and token endpoints from a
    DocuWare instance via OpenID Connect discovery
  - **`exchange_pkce_code()`**: exchanges an authorization code for tokens
- **`examples/oauth2_login.py`**: complete reference implementation of a PKCE login flow,
  including browser launch, local callback server, and CSRF state verification

## [0.7.3] - 2026-03-15

### Fixed

- **`datetime_to_string()`**: millisecond precision was silently lost due to an
  operator precedence bug. Unobservable in practice (DocuWare uses integer seconds),
  but the output was formally incorrect
- **`User.as_dict()`**: `Active=False` was incorrectly dropped from the result,
  making it impossible to represent an explicitly inactive user without `overrides`
- **`default_credentials_file()`**: now respects `~/.config` as the XDG default
  when `$XDG_CONFIG_HOME` is not set; falls back to `~/.docuware-client.cred`
  only on systems where `~/.config` does not exist

### Tests

- Library code (excluding CLI) now at ~92% coverage

## [0.7.2] - 2026-03-14

### Added

- **`QuoteMode`** enum and **`quote_value()`** exported from the top-level package
- **`SearchDialog.search()` / `SearchQuery.search()`**: new `quote` parameter
  (`QuoteMode.PARTIAL` by default) that automatically escapes DocuWare metacharacters
  `(` `)` in field values while preserving wildcards `*` `?`. Pass `QuoteMode.ALL`
  to also escape wildcards, or `QuoteMode.NONE` to disable. Escaping is idempotent

### Fixed

- **Search conditions**: passing a `date`/`datetime` value in a dict-form condition
  previously produced `/Date(ms)/`, which DocuWare rejects as search input with a
  422 error. Values are now serialised as ISO 8601 strings
- **Search conditions**: passing `None` as a field value now correctly produces
  `EMPTY()` (search for documents where the field is empty) instead of the literal
  string `"None"`
- **Error messages**: 4xx/5xx responses now include the server's response body in
  the exception message, making errors much easier to diagnose

## [0.7.1] - 2026-03-14

### Added

- **`FileCabinet.search_dialog()`**: without a key, now returns the dialog marked
  as default in DocuWare instead of the first in the list
- **`Dialog.associated_dialog`**: navigate from a `SearchDialog` to its
  `ResultListDialog` and on to the `InfoDialog` without an extra HTTP call
- **`InfoDialog`**, **`ResultTree`**: new `Dialog` subclasses exported from the
  top-level package, enabling `isinstance` checks for all dialog types
- **`StoreDialog.fields`**: enumerate the index fields of a store dialog before
  calling `FileCabinet.create_document()`

### Fixed

- **`FileCabinet.search_dialog()`**: could not be called more than once reliably

## [0.7.0] - 2026-03-13

### Breaking changes

- **Cookie authentication removed.** Only OAuth2 is supported from this version
  on; OAuth2 requires DocuWare 7.10 or later. If you rely on cookie authentication,
  stay on 0.6.x
- **`.session` files replaced.** Credentials are now stored as JSON in a
  `.credentials` file; existing `.session` files are ignored

### Added

- **`ControlFile`** / **`FieldType`**: generate `.dwcontrol` XML files for the
  DocuWare Document Import service (see KBA-34830, KBA-36502)

### Changed

- **Login errors**: an invalid username or password now raises `AccountError` with
  a clear message instead of a generic HTTP error
- **CLI**: credentials stored at `$XDG_CONFIG_HOME/docuware-client/.credentials`
  (fallback: `~/.docuware-client.cred`)
- **Packaging**: migrated from Poetry to [uv](https://docs.astral.sh/uv/)

## [0.6.3] - 2026-03-07

### Added

- **`Client`**: shorthand alias for `DocuwareClient`
- Stable public API surface via explicit `__all__`

## [0.6.2] - 2026-02-21

### Fixed

- **CLI**: file cabinet lookup is now case-insensitive

## [0.6.1] - 2026-02-18

### Added

- **CLI**: `create`, `update`, `attach`, `detach`, and `get` commands for
  managing documents and attachments from the command line
- **`FileCabinet.create_document()`**: create a data record from index fields
- **`FileCabinet.get_document()`**: fetch a document by ID
- **`Document.update()`**: modify document index fields
- **`Document.upload_attachment()`** / **`DocumentAttachment.delete()`**:
  manage document attachments

## [0.6.0] - 2026-02-16

### Changed

- **HTTP layer**: migrated from `requests` to `httpx`

### Removed

- Dependency on `requests`
