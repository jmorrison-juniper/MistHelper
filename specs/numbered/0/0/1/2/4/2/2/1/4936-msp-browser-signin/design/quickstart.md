# Quickstart: validate the MSP browser sign-in (#4936)

Run these in the worktree `C:\Users\jmorrison\.copilot\session-state\f667cb84-8966-47db-a012-863ebef4bd79\files\msp-signin-worktree` on branch `3924-msp-browser-signin`. Every test uses synthetic Mist responses. No live credential is used. No Mist configuration is written.

## Prerequisites

1. Confirm the branch and base:

   ```powershell
   git branch --show-current        # expect 3924-msp-browser-signin
   git merge-base HEAD b1e86efe3    # expect b1e86efe3
   ```

2. Install the pinned SDK in a virtual environment (the system Python has no mistapi):

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -c "import mistapi; print(mistapi.__file__)"
   ```

   Expect mistapi 0.64.1, the wheel inspected in `design/research.md` R5.

3. Start every test session without Mist environment variables:

   ```powershell
   Remove-Item Env:MIST_APITOKEN, Env:MIST_USER, Env:MIST_PASSWORD, Env:MIST_ORG_ID -ErrorAction SilentlyContinue
   ```

## Scenarios

Test files live under `tests/unit/licensing_history/operator_auth/` (layout in `plan.md` § Structure). The parent creates them during implementation.

| ID | Scenario | Expected result | Proof |
|---|---|---|---|
| V-1 | Portal starts with no environment credentials. `GET /license-history` in operator mode. | 200 sign-in state. No Mist call. `APISESSION` untouched. | `routes/test_state_and_mode.py` |
| V-2 | Password accepted without a second factor | `authenticated`. Session cookie set. Page shows the account line. | `login_and_session/test_sdk_login.py`, `routes/test_sign_in_flow.py` |
| V-3 | Mist asks for a second factor | `mfa_required` (401). Pending cookie set. No session cookie. | `routes/test_sign_in_flow.py` |
| V-4 | Correct code after the password is repeated | `authenticated`. Pending record deleted. | `routes/test_sign_in_flow.py` |
| V-5 | Three wrong codes | Third returns `second_factor_limited` (429). Login name refused for 900 s. | `login_and_session/test_throttles.py` |
| V-6 | Client address over DM-L2 | `rate_limited` (429) from that address. Other addresses unaffected. | `login_and_session/test_throttles.py` |
| V-7 | `listMspOrgs` returns HTTP 403 for one grant | Discovery `refused`, reply `grant_list_refused`. No organization list shown. | `routes/test_discovery.py` |
| V-8 | Zero MSP grants and no direct organization | `empty`, reason `no_managed_organizations`, not an error. | `routes/test_discovery.py` |
| V-9 | Three MSP grants, all readable | `complete`, three organizations, each with name and id, duplicates removed. | `routes/test_discovery.py` |
| V-10 | Export of two selected organizations, one fails to read | `export_incomplete` (502). No file kept. | `tests/unit/mist_access_auth_operator/worker/test_licensing_commands.py` |
| V-11 | Export of two selected organizations, both read | Three formats written under the session directory. Download link works for that session. | `tests/integration/web_portal/licensing_comparison/access/test_operator_routes.py` |
| V-12 | Two browsers, two synthetic accounts | Each browser sees only its own organizations. Browser B cannot download A's file (404). | `isolation/test_two_browsers.py` |
| V-13 | Logout of browser A, then A requests a license route. B stays signed in. | A sees sign-in state. `APISESSION` sentinel never touched. B works. | `isolation/test_two_browsers.py` |
| V-14 | Session past `expires_at` | `session_not_found` (401). Worker closed. Export directory deleted. Evidence: `tests/unit/mist_access_auth_operator/sessions/lifecycle/test_expiry_maintenance.py::test_idle_expired_session_is_purged_without_another_request`; request-time reason mapping is pending (T075). |
| V-15 | Missing CSRF token on `POST /operator/login` | `csrf_expired` (400). No worker started. | Real HTTP case `tests/e2e/web_portal/licensing_comparison/operator_journeys/session_end/test_real_session.py::test_login_without_csrf_is_refused` (400 evidenced). No-worker assertion pending, see T027. |
| V-16 | Non-loopback address over HTTP | `transport_insecure` (403). No worker started. | `routes/test_transport.py` |
| V-17 | Cookie attributes | `HttpOnly`, `SameSite=Strict`, `Path=/`. `Secure` only over HTTPS. `Cache-Control: no-store`. | `routes/test_transport.py` |
| V-18 | Download of another session's name, or a name outside the pattern | 404 with no existence hint. | `isolation/test_export.py` |
| V-19 | `MISTHELPER_LICENSING_CREDENTIAL_MODE` unset | Operator mode. | `routes/test_state_and_mode.py` |
| V-20 | Mode `shared_environment` with `APISESSION` set | Page shows the shared label. Existing behavior. | `routes/test_state_and_mode.py` |
| V-21 | Mode `shared_environment` with a failed operator sign-in | Shared mode still used. No operator session created. | `routes/test_state_and_mode.py` |
| V-22 | Invalid mode value | Startup refused with `invalid_credential_mode`. | `routes/test_state_and_mode.py` |
| V-23 | Log capture over sign-in, refusal, expiry, and download | No password, code, token, digest, or Mist text in any record. | `login_and_session/test_redaction.py` |
| V-24 | Worker child environment | No `MIST_APITOKEN`, `MIST_USER`, `MIST_PASSWORD`, or `MIST_ORG_ID`. | `worker/test_worker_environment.py` |
| V-25 | Worker deadline missed | `timeout` (504). Worker closed. No later command runs. | `tests/unit/mist_access_auth_operator/worker/test_operator_worker.py::test_stalled_call_times_out_closes_the_worker_and_refuses_later_commands` (named by the owner; status code 504 not yet asserted by name) |
| V-26 | Handoff file above 16 MiB | `handoff_too_large`. File removed. | `worker/test_handoff.py` |
| V-27 | Mist 429 on a read | One bounded retry inside the command deadline. A second 429 on the grant list refuses discovery as `grant_list_refused`. No fixed wall-clock wait is claimed (D22). | `tests/unit/mist_access_auth_operator/worker/test_licensing_commands.py` (grant-list 429 case; the retry-once assertion is not yet named) |
| V-28 | Eleventh open with ten live sessions | Refused with `worker_limit_exceeded`. No active session is evicted. Concurrent opens cannot exceed ten. | `tests/unit/mist_access_auth_operator/sessions/test_session_capacity_and_cleanup.py` (delivered owner test; the `login_and_session/test_store_bounds.py` name is historical) |
| V-29 | `WEB_CONCURRENCY=2` set | Operator mode refuses to start with `multiple_workers_detected`. | `routes/test_state_and_mode.py` |
| V-30 | Export POST with a valid selection | 202 with `job_id`, status `queued`, and `status_url`. No file in the reply. | `routes/test_export_jobs.py` |
| V-31 | Job states over one export | `queued`, then `running`, then `complete` with validated DM-F8 files. A failing read ends `failed` with its reason. | `isolation/test_export_jobs.py` |
| V-32 | Second export POST while a job runs | 409 `job_in_progress`. A discovery or comparison call during the job returns 409 `job_in_progress` at once, without waiting for the lock. | `tests/integration/web_portal/licensing_comparison/access/test_operator_routes.py::TestActiveExports::test_busy_export_refuses_another_job_and_reads_without_waiting` (delivered) |
| V-33 | Status of another session's job, or of an expired job | 404 `job_not_found` with no existence hint. | `routes/test_export_jobs.py` |
| V-34 | Logout or expiry during a job | Job `cancelled`. Worker closed before deletion. Only the session's private directory is removed. Sentinel shared files survive. | `isolation/test_export_jobs.py` |
| V-35 | Profile `session_expiry` (verified schema: integer minutes, 10 to 20160, read-only) | Field absent: configured TTL. Field present and valid: `min(configured TTL, minutes * 60)`, and the cookie uses it. Field present and malformed: sign-in refused. Delivery pending from the identity agent. | `tests/unit/mist_access_auth_operator/identity/test_session_expiry_profile.py` and `sessions/lifecycle/test_session_expiry_cap.py` (delivered; included in the 549-passed run) |

Run the scenarios:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/licensing_history -q -p no:cacheprovider
.\.venv\Scripts\python.exe -m py_compile src/mist/access/auth/operator/login/web.py
```

Expected: all pass. Existing CLI and history behavior must remain stable (SC-008). The MSP fixtures now declare `scope: msp` explicitly for #5185.

## Structure and boundary checks

```powershell
git diff --name-only b1e86efe3 -- web_portal/app.py wsgi.py web_portal/templates/base.html web_portal/services/config.py src/foundation/support/utils/rate_limiting.py CHANGELOG.md .specify/feature.json
```

Expected: no output. These files are not edited by this record.

```powershell
git status --short
```

Expected: only the paths in `plan.md` § Touched-file ownership plan.

Child count of each new directory (run after each restructure):

```powershell
Get-ChildItem -LiteralPath src\mist\access\auth\operator -Force | Measure-Object | Select-Object -ExpandProperty Count
Get-ChildItem -LiteralPath tests\unit\licensing_history\operator_auth -Force | Measure-Object | Select-Object -ExpandProperty Count
```

Expect 5 or fewer for each folder.

## Gates before any PR (not run in planning)

Implementation phase only: `ruff check` and `pylint` on the new modules, a bandit scan (no `#nosec` without a justification), the guardrail tests in `tests/guardrails/`, and the changelog policy test `tests/guardrails/test_changelog_fragment_policy.py`.

## Live verification (user only)

These steps need the operator's own credentials, typed in the browser. An agent never requests, stores, or uses them.

- **V-L1** Open the portal's `/license-history` over HTTPS. Confirm the sign-in form appears.
- **V-L2** Sign in with the operator's own account. If the second-factor step appears, enter the password and the current code again.
- **V-L3** Confirm the organization list matches the MSP grants of that account. Confirm a 403 is shown as the refused-list sentence (S12), never as an empty list.
- **V-L4** Export one organization. Confirm the file downloads in this browser only.
- **V-L5** Sign out. Confirm the sign-in form returns and the export link no longer works.
- **V-L6** Start a long export and poll its status route under the gthread worker. The POST must return HTTP 202 within seconds. Record whether the job completes inside its 900 s deadline (DM-L9), and whether the worker heartbeat survives while the job runs. If it does not, report the measured times.
- **V-L7** Record the profile field names returned for `self` (names only, no values). Confirm whether `session_expiry` is present. Do not paste any identity value into chat.

Live success is not claimed until the user reports the V-L1 to V-L5 results.
