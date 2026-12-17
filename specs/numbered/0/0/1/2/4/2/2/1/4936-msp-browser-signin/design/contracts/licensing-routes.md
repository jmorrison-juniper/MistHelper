# HTTP contract: licensing routes by credential mode

Owner: `src/interfaces/portals/licensing_comparison/` (existing routes edited in place) and the new `export/operator_access/` package. Every route picks one mode first, from `MISTHELPER_LICENSING_CREDENTIAL_MODE`, and never falls back to the other mode.

## Mode rules

| Mode | Credential source | Missing credential | Mist calls |
|---|---|---|---|
| `operator` (default) | The browser's operator session (`misthelper_operator` cookie), through the worker | Sign-in state. Status 401 on API routes. Never the shared session. | Only inside the session's worker |
| `shared_environment` | `current_app.config["APISESSION"]`, set at startup from the environment or `.env` | Status 503 `shared_environment_unavailable` | In-process, as today. Page and replies carry the label `shared_environment`. |

An invalid mode value stops startup with `invalid_credential_mode`. In `operator` mode the code never reads, writes, or assigns `APISESSION`, `ORG_ID`, or `MistHelper` globals. A test sets `APISESSION` to a sentinel that raises on any use.

## GET /license-history/state (new, both pages use it)

Response 200, `Cache-Control: no-store`:

```json
{
  "mode": "operator",
  "state": "signed_in",
  "account_email": "operator@example.invalid",
  "data_source": "operator_session",
  "expires_at_utc": "2026-12-17T09:51:02Z",
  "cloud_hosts": ["api.mist.com", "..."]
}
```

- `mode`: `operator` or `shared_environment`.
- `state`: `signed_out`, `mfa_pending`, `signed_in`, `session_ended`, or `shared`. `shared` is the shared mode only.
- `account_email`: set only when `signed_in`. Otherwise `null`.
- `data_source`: `operator_session` or `shared_environment`. The page shows the value as a label.
- `cloud_hosts`: the DM-C6 list. Used to fill the cloud select.

The page renders the state server-side. The JavaScript then refreshes it after sign-in and sign-out.

## Organization list

### GET /api/license-history/organizations

| Status | Body | When |
|---|---|---|
| 200 | `{"status":"complete","organizations":[DM-F5...],"refusal_reason":null}` | Every grant read succeeded and at least one organization is found |
| 200 | `{"status":"empty","organizations":[],"refusal_reason":"no_managed_organizations"}` | No grants at all. Shown as a sentence, not an error. |
| 502 | `{"status":"refused","organizations":[],"refusal_reason":"grant_list_refused"}` | Any `listMspOrgs` call refused. No list is shown. |
| 502 | `{"status":"refused","organizations":[],"refusal_reason":"profile_refused"}` | `getSelf` refused |
| 401 | `{"ok":false,"reason":"session_not_found"}` | No live session: absent, expired, logged-out, or revoked token. No fallback. |
| 503 | `{"ok":false,"reason":"worker_unavailable"}` | Worker failure. |
| 504 | `{"ok":false,"reason":"timeout"}` | A worker command passed its deadline. The worker and its session are closed. Export jobs are cancelled and later polls return 401 `session_not_found` (D28). |
| 409 | `{"status":"running","reason":"job_in_progress"}` | An export job is queued or running for this session. Discovery and comparison return this at once, without waiting for the worker lock. This replaces the earlier 503 `busy` wording for this case. |

Organizations are cached in the session (`discovery`). A new discovery happens at sign-in and when the page loads with no cached snapshot. No query parameter forces a refresh.

## Export

### POST /api/license-history/export

Request JSON: `{"organization_ids": [...], "formats": [...]}` (DM-F7). The request validates first and then starts a background job (DM-J1). It never waits for the export to finish.

| Status | Body | When |
|---|---|---|
| 202 | `{"job_id": "<DM-C7 value>", "status": "queued", "status_url": "/api/license-history/export-jobs/<job_id>"}` | The request is valid and the job is accepted. `Cache-Control: no-store`. |
| 403 | `{"error":"..."}` with reason `organization_not_granted` | A selected organization is outside the discovered list. No Mist call and no job. |
| 400 | `{"error":"..."}` with reason `invalid_input` or `export_limit` | DM-F7 failure. No Mist call and no job. |
| 401 | `session_not_found` | No live session |
| 409 | `discovery_required` | No discovery snapshot in the session |
| 409 | `job_in_progress` | The session already has a queued or running job (DM-L7 = 1) |

### GET /api/license-history/export-jobs/<job_id>

| Status | Body | When |
|---|---|---|
| 200 | `{"job_id","status","reason","organization_count","created_at","finished_at","files":[{"filename","format","size_bytes","url"}]}` | The job belongs to this session. `files` is set only when `status` is `complete`. |
| 401 | `session_not_found` | No live session |
| 404 | `job_not_found` | Unknown, another session's job, or an expired job (DM-L8). The reply gives no existence hint. |

Job outcomes in the status reply:

- `complete`: every file is validated and recorded. Download links are shown.
- `failed` with `export_incomplete`, `handoff_too_large`, `upstream_error`, `worker_unavailable`, or `timeout`: no file is kept (S10 or S18).
- `failed` with `job_deadline_exceeded` is not produced by the current flow. A worker timeout closes the session, so the job is `cancelled` with `job_cancelled`, and a later poll returns 401 `session_not_found` (D28). The S24 sentence stays in the UI contract only as the reason mapping for a future job-level deadline.
- `cancelled` with `job_cancelled`: logout or session expiry ended the session. No download link.

Each file `url` is `/api/license-history/download/<filename>`.

### GET /api/license-history/download/<filename>

| Status | Body | When |
|---|---|---|
| 200 | file, `Content-Disposition: attachment`, the existing media type | The name matches `FILENAME_PATTERN` and exists under the caller's own session directory |
| 401 | `session_not_found` | No live session |
| 404 | none | Any other case, including another session's file. The reply does not reveal that the file exists. |

## Comparison routes

The comparison page and its API use the same mode rules.

| Route | Operator mode | Shared mode |
|---|---|---|
| `GET /license-comparison` | Sign-in state, status 200 | Status 200 with `shared_environment` label. 503 when `APISESSION` is missing. |
| `GET /api/license-comparison/organizations` | Same as `GET /api/license-history/organizations` | Existing behavior |
| `POST /api/license-comparison` | Backend `comparison` command. Result via handoff file. | Existing behavior |
| `POST /api/license-comparison/export` | Backend `comparison` result written as CSV in the session directory | Existing behavior |

The comparison export keeps the existing CSV writer. It is written into the session directory and is downloadable only with the same owner check.

## Headers and caching

- All responses from these routes: `Cache-Control: no-store`. Static files of the blueprint are excluded from this header, so their caching does not change.
- Error replies are JSON with `error` or `reason` only.
