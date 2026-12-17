# Research: MSP browser sign-in for the license history portal (#4936)

Planning evidence for `plan.md`. Each decision lists its evidence, the rationale, and the rejected alternatives. Paths are relative to the checkout `msp-signin-worktree` on branch `3924-msp-browser-signin` (base `b1e86efe3`).

## R1. Reuse the #5087 operator package, restructured

- **Decision**: Import the reviewed operator package from `jmorrison-juniper-operator-bound-portal-auth` as commits, not as a branch merge. Restructure it into a five-child tree before it lands.
- **Evidence**: The branch holds 16 commits on base `4d1feb32`, from `0e5656958` to `1d53d82ac` (`git rev-list --reverse 4d1feb32..jmorrison-juniper-operator-bound-portal-auth`). They touch `src/mist/access/auth/operator/`, `tests/unit/mist_access_auth_operator/`, and the #5087 spec and changelog fragment. The branch was cut from an older base. `git diff b1e86efe3 <branch>` shows deletions of current licensing files, so a merge or rebase onto `main` would delete them.
- **Rationale**: The package already has the SDK login wrapper, identity verifier, bounded session store, worker with allowlist, and the blueprint with CSRF-protected POST routes. Reuse avoids a second login implementation, which the user confirmed.
- **Alternatives rejected**: Merge the branch (deletes current code). Copy the code into a new package (duplicates the security-critical login path). Wait for #5087 to merge (the user asked for a main-based branch with reviewed commits).

## R2. Gaps in the #5087 package that this record must fix

| # | Gap in branch code | Evidence | Fix in this record |
|---|---|---|---|
| G1 | Login cookie is always `secure=True` | `web.py` login and logout | Set `Secure` only when `request.is_secure`. Loopback HTTP omits it. Non-loopback HTTP is refused (FR-021). |
| G2 | No cloud field | `web.py` reads email, password, two_factor only. `login_with_return` takes no cloud. | Add `cloud` to the form. Call `api_session.set_cloud(host)` before login. Verify with `get_cloud() == host`. |
| G3 | Throttle keys only on the login name | `FixedWindowLoginThrottle` is keyed by email | Add a second throttle keyed by client address (FR-020). |
| G4 | Pending second-factor state is absent | `web.py` returns `mfa_required` with no record | Add `PendingSignInStore` (no password, bounded, expiring). Count wrong codes (FR-018, FR-019). |
| G5 | Zero-grant accounts | `identity.py` sets `msp_operator` but does not refuse. `web.py` maps `msp_evidence_missing` to 403. | Keep sign-in for zero-grant accounts. Show "No managed organizations" (FR-026). Remove the `msp_evidence_missing` refusal from the sign-in path. |
| G6 | Verifier uses `mist_get("/api/v1/self")` | `verifier.py` | Use `mistapi.api.v1.self.self.getSelf`, which does not prompt. Constitution: no direct REST call when an mistapi method exists. |
| G7 | Silent truncation | `worker.py` slices `objects[:MAX_RESULT_ITEMS]` (100), and replies cap at 64 KB | Replace with file handoff: the worker writes a session-owned JSON file and replies with its name and count. The parent validates the file. Nothing is truncated silently. |
| G8 | Fixed 20 s worker deadline vs. SDK retry | `request_timeout_seconds` default 20 s. The existing requester sleeps 60 s on HTTP 429. | Per-command deadlines (plan.md). The operator path makes one bounded retry inside the command deadline and refuses explicitly on a second 429 (plan D22). No fixed operator wait is claimed. The shared path keeps its existing behavior. |
| G9 | Per-user process count unbounded | One subprocess per session | `OPERATOR_SESSIONS_MAX = 10` live sessions. A pending open counts against the limit. The eleventh sign-in is refused with `worker_limit_exceeded`. No active operator is evicted. |
| G10 | Expired sessions linger | Expiry checked only on lookup | Add a sweeper thread every 60 s that closes expired workers and removes their export directories. |
| G11 | Environment token inherited by the worker | Branch `_child_environment` must strip `MIST_*` credential variables | Verify in a test that the child environment holds no `MIST_APITOKEN`, `MIST_USER`, or `MIST_PASSWORD`. |
| G12 | Standalone functions | `sdk_login.py` and `verifier.py` hold module-level functions | Constitution II requires classes. Wrap the logic in `OperatorSdkLogin` and `OperatorVerifier`. This gate is recorded in `plan.md` as a required change. |
| G13 | Unused read route | `GET /operator/orgs/<org_id>/sites` is not needed by licensing | Do not register it in this slice. Its worker op is removed from the allowlist unless the owner keeps it. |

## R3. Credential modes: no shared fallback

- **Decision**: Licensing routes read one explicit mode: `operator` (default) or `shared_environment`, from `MISTHELPER_LICENSING_CREDENTIAL_MODE`. In `operator` mode the code never reads `current_app.config["APISESSION"]`, never assigns it, and never writes `MistHelper` globals. An expired, logged-out, or missing operator session returns the sign-in state, never the shared session.
- **Evidence**: The current `history/routes.py` and `routes.py` read `current_app.config.get("APISESSION")` directly. `wsgi.py` sets `_MISTHELPER_MODULE.apisession` for legacy menus. Changing `APISESSION` would switch every browser.
- **Rationale**: Clarification Q3 and FR-012 / FR-031 / FR-036.
- **Alternatives rejected**: Assign the operator client into `app.config` per request (shared across browsers, race-prone). Fall back to shared mode on sign-in failure (silent, FR-012 forbids).

## R4. Process routing: one Gunicorn worker

- **Decision**: Operator sessions stay in process memory. The portal must run one Gunicorn worker process.
- **Evidence**: `container/scripts/start.sh` line 222 starts `gunicorn wsgi:app --workers 1 --worker-class gthread --threads ${PORTAL_THREADS} --timeout 120`. The store is process-local (`session_store.py`).
- **Rationale**: The spec assumes one worker (Assumptions). A second worker would not see the session.
- **Guard**: At startup, if `WEB_CONCURRENCY` is greater than 1, or the process is not gthread with one worker, the operator mode refuses to start with a logged reason. The check reads the environment only, because Gunicorn does not expose its arguments to the app.
- **Open verification**: `--timeout 120` applies to Gunicorn worker heartbeats. Live behavior of long exports under gthread is not verified (see quickstart V-L6).

## R5. Mist SDK contract (verified against the pinned wheel)

- **Pinned version**: `requirements.txt` pins `mistapi==0.64.1`. `pyproject.toml` allows `>=0.64.1,<0.65`. Local Python here does not have mistapi installed. The wheel was downloaded with `pip download` into a temp folder outside the repository and inspected.
- **`APISession.login_with_return(apitoken=None, email=None, password=None, two_factor=None) -> dict`**: returns `{"authenticated": bool, "error": ...}`. With `two_factor`, it calls `_process_login`, then `_two_factor_authentication`. It returns `{"authenticated": False, "error": "2FA authentication failed"}` for a rejected code. It returns the raw `/api/v1/self` body as `error` when `two_factor_required` is true. It returns `"credentials are missing"` when no credentials are set. It sets `self._session = self._new_session()` on each call, so each attempt is a fresh HTTP session.
- **SDK logging risk**: `login_with_return` logs `LOGGER.error("...login/pwd auth failed: %s", error_login)`. The error value can hold Mist text. The worker silences the SDK (branch `silence_sdk_output`). The parent never calls the SDK, so no SDK log reaches the parent logger. A test proves no credential text appears in the parent log (R9).
- **`set_cloud(cloud_uri)`**: accepts the four hard-coded hosts (`api.mistsys.com`, `api.ac99.mist.com`, `api.gc1.mistsys.com`, `api.us.mist-federal.com`) or a `host` value from `CLOUDS`. It logs an error and sets an empty URI when the value is invalid. The worker checks `get_cloud()` afterwards.
- **`CLOUDS` in 0.64.1** (12 hosts): `api.ac5.mist.com`, `api.gc5.mist.com`, `api.gc7.mist.com`, `api.eu.mist.com`, `api.gc3.mist.com`, `api.ac6.mist.com`, `api.gc6.mist.com`, `api.mist.com`, `api.gc1.mist.com`, `api.ac2.mist.com`, `api.gc2.mist.com`, `api.gc4.mist.com`.
- **SDK methods used**: all exist in the wheel. `mistapi.api.v1.self.self.getSelf`, `mistapi.api.v1.msps.orgs.listMspOrgs`, `mistapi.api.v1.const.license_types.listLicenseTypes`, `mistapi.api.v1.orgs.licenses.getOrgLicensesSummary`, `mistapi.api.v1.orgs.licenses.getOrgLicensesBySite`, `mistapi.api.v1.orgs.inventory.getOrgInventory`.
- **Missing from the spec**: the spec omitted `getOrgInventory`, which the existing collector pages through. The spec now lists it.
- **Profile `session_expiry` (verified schema)**: The local API reference `documentation/mist-api-openapi31json.json` defines `GET /api/v1/self` 200 as `Admin` (`#/components/schemas/admin`). Its `session_expiry` property is an `integer`, format `int64`, in **minutes**, with `minimum` 10, `maximum` 20160, and `readOnly` true. The description reads "Session lifetime for the admin, in minutes". The same field appears in the org examples. The pinned SDK wheel does not model the field, so the portal reads it from the raw `getSelf` payload. Verification of a live account is still pending (V-L3 and V-L7, user only).

## R6. Session lifetime and limits

- **Decision**: Default operator session TTL is 8 hours (28800 s). The configured bounds are 900 to 43200 seconds. The profile `session_expiry` is a verified integer in minutes, 10 to 20160 (R5). The effective lifetime is decided as follows:
  - Field absent: the effective lifetime is the configured TTL.
  - Field present and malformed (not an integer, or outside 10 to 20160): refuse the sign-in. Do not fall back to the configured TTL.
  - Field present and valid: the effective lifetime is `min(configured TTL, profile_minutes * 60)`.
  - The HTTP cookie and the stored `expires_at` use the effective lifetime.
  - Pending sign-in TTL is 300 seconds. Failures: 5 per login name per 900 seconds. 20 per client address per 900 seconds. Wrong second-factor codes: 3 per pending record, then the login name is refused for 900 seconds.
- **Evidence**: The branch's `DEFAULT_SESSION_TTL` is 8 hours. The branch's `FixedWindowLoginThrottle` is the pattern. The repository has no existing expiry setting (grep for `session_expiry`, `SESSION_EXPIRY`, `PERMANENT_SESSION_LIFETIME`, `max_age` in `src` and `web_portal` returns only favicon and cache headers).
- **Rationale**: Bounded, explicit, and it matches the verified SDK limit.
- **Alternatives rejected**: Read the lifetime only from Mist (not available in 0.64.1). Use the rate-limit pacer (`rate_limiting.py` is a PID request pacer, not a login limiter).

## R7. Organization discovery and export semantics

- **Decision**: Discovery calls `getSelf`, then `listMspOrgs` once per verified MSP grant. Direct organizations come only from `privileges` entries with `scope == "org"`. Any refused `listMspOrgs` call sets discovery status to `refused`, and the page shows the refused-list error and no list. A zero-grant account gets status `empty`. Export is atomic: one unreadable organization stops the whole export and writes no file.
- **Evidence**: The current `OrganizationAccess.discover()` adds the direct organization from `ORG_ID`, so the reported account showed one direct organization, and a 403 on `listMspOrgs` still returned status 200 with the direct organization. The current `history/service.py` writes per-org failure entries, which is not allowed in operator mode (FR-025, SC-005).
- **Rationale**: FR-024, FR-025, FR-035, and the spec's failure safety test.
- **Alternatives rejected**: Keep the partial list with a banner (the user reported that behavior as the bug).

## R8. Output files and owner binding

- **Decision**: Each operator session owns a private directory below `DATA_DIR`. Its name is a random worker identifier, not the owner digest. The owner digest (64 hex, SHA-256 of the cookie token) is kept only in server memory as the lookup key. The backend supplies the validated directory. File names reuse `mist_org_license_history_<UTC>_<8 hex>.<ext>`. The download route resolves names only inside the caller's private directory. Other names return 404 without an existence signal. Logout, expiry, and session close delete the private directory after the worker is closed.
- **Evidence**: The existing `LicenseHistoryFiles.resolve_download` is contained in one shared directory, so it has no owner check. `DATA_DIR` default is `data`.
- **Rationale**: FR-032 to FR-035. Product outputs stay under `data/` (constitution).
- **Retention decision**: Files are removed at logout or expiry. This is a default chosen here, not an operator requirement in the spec. The plan fixes this default. No operator confirmation is needed.

## R9. Logging and redaction

- **Decision**: Use ASCII log lines with reason codes. Never log the email, password, two-factor code, cookie token, session digest, or Mist text. The failure record holds UTC ISO time, outcome, and client address only. The SDK console and logger are silenced in the worker.
- **Evidence**: Constitution V and III. The branch test `test_child_process_returns_only_the_reason_code` proves the child reply path. The SDK `LOGGER.error` lines in `login_with_return` are the risk.
- **Test**: Capture every log record (`caplog`, all loggers) during sign-in, refusal, expiry, and download. Assert that no test secret string appears.

## R10. Blueprint registration without editing `web_portal/app.py`

- **Decision**: Register the operator support from the licensing blueprint with `licensing_comparison_bp.record_once(...)`. `WebPortalApp._register_blueprints` already registers the licensing blueprint, so `web_portal/app.py` stays unchanged. The record hook registers the operator blueprint, reads the mode, and builds the session service from `app.config["DATA_DIR"]`.
- **Evidence**: `web_portal/app.py` lines 184 to 206 register the licensing blueprint. The CSRF middleware is applied in `_apply_security` before `_register_blueprints`, so the operator POST routes get CSRF protection (order is verified in `create_app`).
- **Rationale**: Open PR #4208 owns `web_portal/app.py` and `templates/base.html`. This plan avoids both.
- **Alternatives rejected**: One-line change in `app.py` (conflict risk). New wrapper module that re-exports the blueprint (constitution II forbids wrappers).

## R11. UI placement without editing `base.html`

- **Decision**: Put the sign-in panel and the sign-in links in `licensing_comparison/templates/` and in `web_portal/templates/operations.html` content block. Do not edit the navbar in `base.html` in this slice. A navbar link is recorded as a follow-up for the parent after #4208 lands.
- **Evidence**: `base.html` line 76 gates the Licensing Comparison nav item on `LICENSING_COMPARISON_NAV_ENABLED`. The operations template has a single content block (lines 2 to 205).

## R12. Constitution conflicts found and how each is handled

- **Five-item rule**: `src/interfaces/portals/licensing_comparison` has 8 children (non-compliant, grandfathered). `web_portal` has 7. `tests/unit` has 51. `tests/integration` has 26. `documentation` has 73. `changelog.d` has 339 and is a process folder. New code goes only into compliant nested folders. See `plan.md` § Structure.
- **Branch name**: The user-directed branch is `3924-msp-browser-signin`. The constitution pattern is `feat/<issue>-<slug>`. The user direction is followed and the deviation is recorded.
- **Export boundary**: The constitution requires `DataExporter.write_with_format_selection()` for API exports. The existing history writers in `export/history/writers.py` do not use it. This slice reuses those writers unchanged and adds no new writer. It records the gap as a separate tracked remediation.
- **Standalone functions**: Constitution II. See G12.

## R13. Backend handover instead of parent import

- **Decision**: The #5087 backend owner delivers a fresh `main`-based branch. It holds the 16 reviewed commits, regrouped into `identity/`, `login/`, `sessions/`, `worker/`, and `__init__.py`, with imports updated without aliases. The parent imports the ordered range after handover and does not edit the auth package before handover.
- **Evidence**: Coordination decision confirmed after planning. The old branch base is older than `main`, so a merge would delete current licensing files (R1).
- **Rationale**: One owner for the security-critical package, a reviewable committed range, and no parallel edits. The regrouped layout meets the five-item rule without a new direct child.
- **Alternatives rejected**: The parent restructures the package (parallel edits to security code). Merging the old branch (deletes current code).

## R14. Long exports as a bounded background job

- **Decision**: `POST /api/license-history/export` validates the request, returns HTTP 202 with a job identifier, and the page polls `GET /api/license-history/export-jobs/<job_id>`. The `history_export` command has its own 900 s deadline (DM-L9). A session runs one job at a time (DM-L7). Logout and expiry cancel jobs, stop the worker, and then delete only that session's private files.
- **Evidence**: Gunicorn runs with `--timeout 120` (R4). Holding a long export inside one request is unverified under gthread (V-L6).
- **Rationale**: No request waits for the export. Failure and cancellation appear as statuses. The deadline is separate from the synchronous read deadlines.
- **Alternatives rejected**: A synchronous export with a longer Gunicorn timeout (changes the container command, which this record does not own). A shared job queue (a new operational store, out of scope).

## Open items this research cannot close without a live user login

- The live profile of the MSP account: whether `getSelf` returns `session_expiry`, and the exact `privileges` shape for MSP grants. Tests use synthetic responses. The #5087 `test_admin_privilege_contract.py` pins the documented schema.
- The live 403 behavior of `listMspOrgs` for the reported account. Confirmed by the user from the live page. It is not re-tested in this planning phase.
