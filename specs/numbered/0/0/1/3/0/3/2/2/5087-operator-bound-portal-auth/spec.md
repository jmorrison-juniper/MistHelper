# Feature Specification: Operator-Bound Portal Authentication

**Feature Branch**: `jmorrison-juniper-operator-bound-portal-auth`
**Issue**: #5087 (parent request #5058, campus fabric clone)
**Status**: Draft

## Problem

The web portal serves one application-wide Mist API session (`app.config["APISESSION"]`,
set in `web_portal/app.py`). The portal has no operator authentication. The security
configuration in `web_portal/services/config.py` says the address allowlist is the only
access control. An allowlist, a CSRF token, or a browser cookie does not identify an
operator. A campus clone must not show protected organization data or approve a clone
until the portal knows which Mist identity is acting.

## Scope

In scope:

- A pure, independently testable operator authentication module under
  `src/mist/access/auth/operator/`. The `mist` package holds the access and authentication code.
- Operator identity derived only from a successful `GET /api/v1/self` call.
- A server-side session store. The browser holds an opaque random token. The store maps the
  SHA-256 digest of that token to one operator-bound Mist client.
- Organization authorization from the `privileges` list of the verified Mist identity.

Out of scope:

- Editing `web_portal/app.py`. Open PR #4208 owns that file. Wiring the module into the
  Flask app is a later integration step.
- Any Mist write. The module issues one read-only `GET /api/v1/self` per login.
- Changes to the IP allowlist, CSRF, or CSP settings. Those gates stay as they are.

## Functional Requirements

- **FR-001**: The portal MUST derive the operator identity from the Mist `/api/v1/self`
  response. A cookie value, a form field, or a query parameter MUST NOT supply the identity.
- **FR-002**: Login MUST fail when `/api/v1/self` returns a proxy error, a non-200 status,
  a non-dict body, a missing user `id`, a missing `email`, or a two-factor challenge that
  the operator did not pass.
- **FR-003**: The verifier MUST NOT call `APISession._getself()`. That method calls `input()`
  on failure, and a web request must not block on stdin.
- **FR-004**: Each login MUST bind one fresh Mist client to one operator session. A client
  object MUST NOT be bound to two live sessions.
- **FR-005**: The store MUST keep only the SHA-256 digest of the browser token. A raw token
  MUST NOT appear in a log line or in the store.
- **FR-006**: A session MUST expire after its time-to-live. An expired session MUST NOT
  resolve, and the store MUST delete it.
- **FR-007**: An organization request MUST be allowed only when its `org_id` appears in the
  verified `privileges` list. Any other `org_id`, including an empty value, MUST be denied.
- **FR-008**: An API token supplied by an operator MUST be one token. A comma-separated list
  or a token with whitespace MUST be rejected, because `APISession.set_api_token` accepts a
  comma-separated list and rotates through it.
- **FR-009**: The browser cookie MUST be `HttpOnly`, `SameSite=Strict`, and `Secure` when the
  portal runs behind TLS.

## Assumptions

- The operator supplies a personal Mist API token. Password login with two-factor
  authentication is a later step, because it needs an interactive challenge flow.
- Sessions live in process memory. A restart signs every operator out. Persistence is out of
  scope.
- The `privileges` list in `/api/v1/self` is the authority for organization access. The
  campus clone must still check the operator role for each write, in a later step.

## Known Limitations

- **Not integrated.** No route, cookie handler, or organization guard calls this module.
  The clone has no write path that checks `require_org_access` or an operator role.
  Destination writes stay disabled until integration and a verified MSP operator check exist.
- **Personal API token only.** The spec requires a verified MSP operator. A personal
  token does not prove the MSP role. The MSP login flow is not built.
- **Password and MFA login contract (mocked, `tests/unit/mist_access_auth_operator/test_sdk_login_contract.py`).**
  `APISession.login_with_return` does not prompt when the password is absent. It returns
  `credentials are missing`. It refuses an MFA account when no code is sent, and it returns the raw
  `/api/v1/self` body as `error`. A correct code completes the login. A rejected code stops before
  `/api/v1/self`. The login already set the Mist HTTP cookies before the MFA check, so the portal must
  discard the SDK client whenever `authenticated` is false. The method `login()` calls `_getself`, which
  prompts on stdin, so the portal must not call it. A set `MIST_APITOKEN` takes the token branch and
  ignores the password, so the portal must build its client with no environment token.
  Console output: a failed login prints the Mist `detail` through `CONSOLE.error`. The portal must not
  enable debug console logging.
- **Environment token loads at construction.** `APISession.__init__` reads `MIST_APITOKEN` and
  calls `set_api_token(..., validate=True)`. That validation calls Mist with a real GET, before any
  operator code runs. A process that sets `MIST_APITOKEN` makes a Mist request when it builds any
  client. `login_operator_session` clears the inherited token before the password POST, but it cannot
  stop the construction call. The portal must start without `MIST_APITOKEN` in its environment.
- **Failure data and console output.** `login_operator_session` returns only a fixed reason code. The
  SDK still prints the Mist `detail` to its console on a failed login, at the default level. A child
  process test proves this (`test_child_process_returns_only_the_reason_code`). A per-operator child
  process isolates the SDK global console and logger from the portal process. The parent must forward
  only the reason code and never the child stdout or stderr.
- **Long-lived worker (`src/mist/access/auth/operator/worker.py`).** One worker process holds one SDK
  client. It reads JSON lines on stdin and writes one JSON reply line on stdout. Its SDK console output
  goes to stderr, so it cannot corrupt the reply stream. Guarantees, proved with mocked HTTP only in
  `tests/unit/mist_access_auth_operator/test_operator_worker.py`:
  - Reads need a verified login. A read before login sends no request.
  - Only the allowlisted names `self` and `org_sites` run. Any other name sends no request.
  - `org_sites` needs a UUID org id that the verified grant includes. Other ids send no request.
  - A failed login closes the worker. A shutdown closes the worker. A closed worker refuses every command.
  - Replies carry scalar fields only, at most 100 rows, and at most 64 KB. An oversized reply is refused.
  - A Mist error returns the HTTP status only, never the body.
  - Two worker processes answer only for their own operator, and each exits on shutdown or end of input.
- **Unproven.** The worker runs as the same OS user as the portal, so an operator with local access can
  read its memory. Input is trusted to come from the parent process only. The protocol has no
  authentication and no rate limit. The worker does not restart after a crash. Real Mist response
  shapes and status codes are untested.
- **Timeouts and serialization (mocked).** Each command runs on a daemon thread with a deadline of
  `request_timeout_seconds`, which defaults to 20 seconds. A command that misses its deadline returns
  `timeout`, and the worker closes, so no later command runs. Commands hold one lock. A caller that
  waits longer than the deadline for the lock gets `busy`. Tests prove the timeout closes the worker,
  a child process exits after a timeout, and three concurrent callers never overlap in the SDK.
  A timed-out SDK call keeps its daemon thread until the underlying call returns. Only the process
  exit ends it.
- **SDK output containment (mocked).** The worker process calls `silence_sdk_output()` before any
  authentication. That sets the SDK console level to 0 and disables the `mistapi` logger in that process
  only. The parent process logging is unchanged. The parent drains child stderr into memory and never
  writes it to a file. Tests prove a planted password and the Mist detail reach no reply, no stdout,
  no stderr, no output file, and no parent log record. A negative control with silencing off shows the
  detail reaching stderr, so the containment test can fail. In-process use without the silencer still
  records the Mist detail in the SDK logger. The portal must not forward `mistapi` log records.
- **Forced termination (mocked).** A parent that kills a child during a hung SDK call gets a dead
  process, and its stderr reader ends. An in-process hung command leaves one daemon thread until its
  SDK call returns, and then that thread ends.
- **Parent-side lifecycle (`worker_client.py`, `worker_process.py`, mocked).** `WorkerClient` is bound
  to one operator session. Every request names its session, and a mismatch is refused before any
  process starts. The client allows only login, shutdown, and the two allowlisted reads, so no write
  command can pass. Requests run one at a time under a deadline. A reply that is late, malformed,
  oversized, or missing ends the process. A failed login ends the process at once. A shutdown waits
  briefly, then ends it. The client drains stderr into nothing, so no child text persists. The
  production entry point `worker_process` starts with no `MIST_*` variable and writes no reply
  unless it is asked. Tests cover each rule above, a silent process at the startup deadline, a
  serialized late caller that must never restart a closed worker, and an exit code of 0 after shutdown.
  Integration gap: no portal code creates or closes a `WorkerClient`. Writes stay disabled.
- **Session binding (`operator_sessions.py`, mocked).** `OperatorSessionService` starts one worker per
  login and stores the session with its worker in `OperatorSessionStore`. The identity comes from the
  worker reply, which now carries org grants and an MSP flag. The MSP flag is set only when Mist reports
  a privilege with `scope` equal to `msp`. That field name is unverified against live Mist, so a live
  account without it fails closed. The store releases the worker on close and on expiry. Tests cover
  separate workers per operator, token isolation, authorization before any worker read, forged tokens,
  failed login, missing MSP evidence, incomplete identity, expiry, close, and absence of secrets in
  replies and logs. Integration gap: no portal route calls this service, and writes stay disabled.
- **MSP and grant contract (checked against the local OpenAPI and SDK).** `GET /api/v1/self` returns
  the `Admin` response, whose `privileges` field is a list of `admin_privilege` entries. The schema
  gives `scope` values `msp`, `org`, `orggroup`, `site`, and `sitegroup`. It requires `msp_id` for
  `msp` and `org_id` for `org`. The SDK reads `scope == "msp"` together with `msp_id`. The parser now
  grants an organization only for scope `org`, and it counts MSP evidence only for scope `msp` with a
  non-blank `msp_id`. Gaps that remain: an MSP-wide grant gives no per-organization read here, so the
  operator is denied, and site, site-group, and org-group grants are denied too. The schema documents
  the fields but not Mist's runtime response for a real MSP account, so live evidence is still missing.
- **Portal integration path (read only, no portal file edited).** The only supported registration point
  is `WebPortalApp._register_blueprints` in `web_portal/app.py`. That file belongs to #4208. A new
  blueprint for operator login and reads needs one registration line there. `web_portal/routes/operations.py`
  is owned by open PR #5173, so it must not change without a handover. The path is: a new blueprint
  module outside those files, with `OperatorSessionService` for login and reads and the store cookie
  from `session_cookie_attributes`, plus a single registration line that the owner of #4208 applies.
- **Operator blueprint (`web.py`, unregistered).** `create_operator_blueprint` builds routes under
  `/operator`: POST `/login`, POST `/logout`, and GET `/orgs/<org_id>/sites`. Nothing registers it.
  The cookie holds only the store token, set with `HttpOnly`, `SameSite=Strict`, and `Secure` by default.
  Every response sets `Cache-Control: no-store`. Input is bounded. Failures return fixed reasons, and
  tests show the password and Mist detail never reach a response or a log. Tests use a Flask app with
  CSRF protection and mocked worker processes. Known gaps: CSRF relies on the portal-wide protection
  that `SecurityMiddleware` applies, and the test app proves it only for itself. The caller must pass
  `secure_cookie=False` on plain HTTP, and the module does not refuse that. The cookie lifetime must
  match the store TTL, and the module does not check it. No login rate limit exists. The production
  worker factory and the cloud host are not wired. Registration needs the owner of `web_portal/app.py`.
- **Cookie, CSRF, throttle, and worker evidence (this change).** The cookie lifetime now comes from the
  store TTL (`OperatorSessionService.session_ttl_seconds`), so `Max-Age` matches the absolute expiry.
  The cookie is always `Secure`, and no insecure option exists. The portal's CSRF is applied by
  `SecurityMiddleware` through `CSRFProtect.init_app`, and the blueprint tests use that real middleware
  with its IP allowlist. The portal has no login rate limit, so `create_operator_blueprint` requires a
  `LoginThrottle`. `FixedWindowLoginThrottle` is provided, but it is not wired to the portal. The portal
  runs `gunicorn --workers 1 --worker-class gthread` (`container/scripts/start.sh`). Sessions live in one
  process's memory, so more than one worker process would break session routing. Registration stays
  blocked until the portal owner wires a throttle and keeps one worker process.
  Memory left after a kill. Real Mist timing and response shapes. Protection against a debugger or a
  same-user process that reads child memory.
- **Logging boundary (#5143, mocked).** The only supported entry point is `run_stdio_worker`. It
  silences the SDK before any work starts, and it turns any uncaught failure into one fixed reply with
  exit code 1, so no traceback reaches stderr. Tests check each supported command (login, self read,
  org sites read, shutdown) for response data in logs. Tests check that an SDK exception message
  reaches neither the reply nor the logs, and that a crash in the child leaves no traceback. The probe
  confirmed that an uncaught Python exception prints its message to stderr, so the crash test is
  meaningful. Gaps not covered: the in-process SDK logger without the entry point, and a debugger
  attached to the child.
- **SDK response logging (issue #5143).** `mistapi.APIResponse.__init__` prints the full
  response body with `console.debug` on an HTTP status of 400 or more, or when the body has an
  `error` field. `mist_get("/api/v1/self")` uses that path. The module cannot suppress that
  output without changing the process-global SDK console. The default console level (INFO)
  hides it, but a debug console level exposes the body. Do not enable debug console logging
  on a portal that serves operators.
- **Evidence limit.** All login tests use mocked HTTP and synthetic credentials. No test checks the
  live Mist response shape for an MFA success.

## Verification

- Unit tests in `tests/unit/mist_access_auth_operator/` cover each FR with fakes. No test calls Mist.
- The existing web portal test suite must still pass.
