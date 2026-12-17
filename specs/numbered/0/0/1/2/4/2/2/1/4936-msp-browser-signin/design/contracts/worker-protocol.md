# Worker protocol: one SDK process per operator session

Owner: `src/mist/access/auth/operator/worker/` (backend handover, items H6 and H7). The parent calls only `run_licensing(token, command, payload)`. The child side is `worker.py` and `worker_process.py`. `licensing_commands.py` holds the fixed command set.

## Transport

- One child process per session. Commands on stdin, one JSON line each. Replies on stdout, one JSON line each. SDK console and logger output goes to stderr. The parent drains stderr into memory and never returns it.
- Child command line: `[sys.executable, "-m", "<package>.worker.worker_process"]`. The package path changes when the package is restructured (plan.md). The parent must use the new path.
- Child environment: the parent's environment minus `MIST_APITOKEN`, `MIST_USER`, `MIST_PASSWORD`, `MIST_ORG_ID`, and every other `MIST_*` value. Plus `PYTHONUNBUFFERED=1`.
- Request bound: a request is UTF-8 JSON up to 16 MiB. A selection of 2001 organization IDs, which encodes to 80156 bytes, is accepted (#5196). A real child round trip with 2001 organizations verifies this. A request above the bound is refused and is never truncated. Reply line limit: 65536 bytes (64 KiB). A reply above 64 KiB uses a contained JSON handoff file (below).
- Deadlines (seconds): `login` 60, safe status 30, `organizations` 60, `comparison` 120, `history_export` 900 plus a 30 s grace (DM-L9). Lock wait equals the command's deadline, measured from lock acquisition, so queue time before the lock is not counted. A missed deadline returns `timeout` (504) and closes the worker. The worker is bound to its session, so the timeout also closes the session: its export jobs are cancelled (`job_cancelled`), its private files are removed, and a later status poll returns 401 `session_not_found`. The job is not reported as `failed` with `job_deadline_exceeded` (D28). While an export job runs for the session, discovery and comparison return `job_in_progress` (409) at once, without waiting for the lock.
- One lock per worker. A second caller waiting beyond its deadline gets `busy`.

## Allowed operations (allowlist)

| `op` | Fields | Reply |
|---|---|---|
| `login` | `email` (DM-F1), `password` (DM-F1), `two_factor` (optional), `cloud` (DM-C6), `handoff_dir` (absolute path, DM-F3) | `{"ok":true,"reason":"authenticated"}` or `{"ok":false,"reason":<DM-F4 set>}` |
| `run_licensing` `status` (safe status read) | none | Scalar identity fields and `session_expiry` when present. No secret values. |
| `run_licensing` `organizations` | none | `{"ok":true,"handoff":"<file>","status":...,"grant_count":n}` |
| `run_licensing` `comparison` | `organization_ids` (DM-F7, checked against the discovered list), `manual_rows` (validated by the existing `LicensingComparisonService`), `purchased_amounts` | Same as above, with `kind` `compare` |
| `run_licensing` `history_export` | `organization_ids` (DM-F7), `formats` (DM-F7), session export directory (handover H7) | Job result (DM-J1): files validated against DM-F8, or `ok` false with a reason. Runs under the command deadline (900 s plus 30 s grace from lock acquisition). |
| `shutdown` | none | `{"ok":true}`, then the child exits |

Any other `command`, or any write, is refused with `operation_not_allowed` and sends nothing to Mist. Writes are not in the allowlist.

## Handoff file (replaces the silent truncation)

- The worker writes its result as UTF-8 JSON to `<handoff_dir>/handoff_<kind>_<8 hex>.json`. It refuses any path outside `handoff_dir` (resolved, containment checked).
- The file holds at most 16 MiB (DM-F9). Larger writes are removed and the reply is `handoff_too_large`.
- The parent reads the file once, validates it against the schema for its kind, deletes it, and then uses the data. An invalid file is refused with `export_incomplete` and deleted.
- Organization lists are never cut to a fixed row count, and no organization-count cap applies. A discovery error or incomplete manifest refuses the whole snapshot (no list is published).

## Mist error handling

- A Mist failure returns the HTTP status and a fixed text, never the Mist body: `{"ok":false,"reason":"upstream_error","status":<int>}`.
- HTTP 429 on a grant-list read: one bounded retry inside the command deadline, with no fixed wall-clock wait claimed. A second 429 refuses discovery as `grant_list_refused` (see `licensing-routes.md`). No partial list is published. A second 429 on another read fails the export with no file (`export_incomplete`), or returns `upstream_error` with status 429 where no export is involved. Named evidence: `tests/unit/mist_access_auth_operator/worker/test_licensing_commands.py` (grant-list 429 refusal, and `test_incomplete_license_read_writes_no_file` with 429 summary status).
- HTTP 403 on `listMspOrgs`: the discovery returns `grant_list_refused` (see `licensing-routes.md`). No retry.

## Reads use the existing licensing code

- `organizations` reuses the `OrganizationAccess.discover()` logic, with these changes for operator mode: no `ORG_ID` direct organization, a refused grant read sets `status` to `refused`, and the shared 60 s retry sleep is not used on the operator path (bounded retry inside the command deadline, D22).
- `comparison` reuses `LicensingComparisonService` through its existing `ServiceContext`, passing the worker's `api_session` and a retry wait parameter. The retry parameter is the only change to `api.py`.
- `history_export` constructs `LicenseHistoryService(ServiceContext(...))` with the worker's session, then calls `export(selected_ids, formats, data_directory)`. No `build` method exists. In operator mode, any failed read returns `export_incomplete` without a published file.
- Every call uses the mistapi method names in `spec.md` (Mist Cloud Transport Requirements), including `getOrgInventory` with paging.

## Process limits

- `OPERATOR_SESSIONS_MAX = 10` live sessions, with pending opens counted. The eleventh open is refused with `worker_limit_exceeded`. No active session is evicted (DM-S3, DM-S4).
- A worker that loses its authentication during a request is treated as `session_expired`. It is not restarted. An absent or expired store token is `session_not_found` (401), as in `licensing-routes.md`.
- End of input (parent exit) makes the child exit.
- Session close (logout or expiry) runs the close hook (handover H10): cancel the session's export jobs, stop the worker, then delete the session directory. If cleanup fails, the close raises `OperatorCleanupError`, and the open path can return `cleanup_failed`.
