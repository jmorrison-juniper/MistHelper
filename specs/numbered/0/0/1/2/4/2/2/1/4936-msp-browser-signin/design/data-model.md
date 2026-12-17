# Data model: MSP browser sign-in (#4936)

Exact constraints for each field. A value outside its constraint is refused before any Mist call, and the refusal uses the reason code listed. All numeric limits are the fixed defaults recorded in `plan.md` § Limits.

## Constants

| ID | Name | Value | Rule |
|---|---|---|---|
| DM-C1 | `SESSION_COOKIE_NAME` | `misthelper_operator` | Exists in the #5087 `session_store.py`. Holds only the opaque token. |
| DM-C2 | `PENDING_COOKIE_NAME` | `misthelper_operator_pending` | New. Holds only the pending token. |
| DM-C3 | `TOKEN_BYTES` | 32 | `secrets.token_urlsafe(32)`, which is 43 URL-safe characters. |
| DM-C4 | `DIGEST_ALGORITHM` | SHA-256, hexadecimal | Stored digests are 64 lowercase hex characters. Raw tokens are never stored. |
| DM-C5 | `LOOPBACK_NETWORKS` | `127.0.0.0/8`, `::1/128` | Checked on `request.remote_addr` with `ipaddress.ip_address(...).is_loopback`. The `Host` header is never used. |
| DM-C6 | `CLOUD_HOSTS` | 16 values | The four `set_cloud` literals (`api.mistsys.com`, `api.ac99.mist.com`, `api.gc1.mistsys.com`, `api.us.mist-federal.com`) plus the 12 `CLOUDS` hosts listed in `design/research.md` R5. Read from the pinned mistapi at build time. A value outside this set is `cloud_rejected` with no call. The backend accepts only these hosts (handover H5). |
| DM-C7 | `JOB_ID_FORMAT` | 32 lowercase hex characters | `secrets.token_hex(16)`. Matches `^[0-9a-f]{32}$`. Names an export job (DM-J1.job_id). Lookups also check the owner digest. |

## Limits (planned defaults)

| ID | Limit | Value | Bounds | Reason when reached |
|---|---|---|---|---|
| DM-L1 | Failures per login name | 5 | 1 to 20 | `rate_limited` (HTTP 429) |
| DM-L1w | Window for DM-L1 | 900 s | 60 to 3600 | |
| DM-L2 | Failures per client address | 20 | 1 to 200 | `rate_limited` (HTTP 429) |
| DM-L2w | Window for DM-L2 | 900 s | 60 to 3600 | |
| DM-L3 | Wrong second-factor codes per pending record | 3 | 1 to 5 | `second_factor_limited` (HTTP 429), and the login name is refused for DM-L3w |
| DM-L3w | Refusal after DM-L3 | 900 s | 60 to 3600 | |
| DM-L4 | Pending sign-in lifetime | 300 s | 60 to 900 | Pending record deleted, reason `pending_expired` |
| DM-L5 | Pending records held | 100 | 10 to 1000 | Oldest pending record deleted |
| DM-L6 | Login-failure keys held (per table) | 10000 | 100 to 100000 | Oldest window deleted |
| DM-L7 | Running export jobs per session | 1 | 1 to 1 | `job_in_progress` (HTTP 409) |
| DM-L8 | Finished export job retention | 900 s | 60 to 3600 | Job record deleted. Later reads return `job_not_found` (HTTP 404). |
| DM-L9 | History export command deadline | 900 s, plus a 30 s grace, measured from worker lock acquisition | 300 to 1800 s | Timeout returns `timeout` (504), closes the worker and the session, cancels the job (`job_cancelled`), and removes its private files (D28). Queue time before the lock is excluded. There is no absolute job deadline. |

## Fields

### DM-F1 Account sign-in attempt (request body, never stored)

| Field | Type | Required | Constraint | Refusal |
|---|---|---|---|---|
| `email` | text | yes | Trimmed. 3 to 320 characters. Matches the shape `^[^@\s]+@[^@\s]+\.[^@\s]+$`. Linear string checks enforce this shape without pattern backtracking. Lowercased for the throttle key only. | `invalid_input` (400) |
| `password` | text | yes | 1 to 1024 characters. Not trimmed. Never logged, stored, or returned. | `credentials_missing` (400) when empty. `invalid_input` when over length. |
| `two_factor` | text | no | Absent or empty means no code. When present: `^[0-9]{4,16}$`. | `invalid_input` (400) |
| `cloud` | text | yes | Exactly one of DM-C6. | `cloud_rejected` (400) |

The request is form-encoded. CSRF is checked first (flask-wtf, header `X-CSRFToken`). A missing or wrong token returns the form-expired reason (`csrf_expired`, HTTP 400) before parsing.

### DM-F2 Pending sign-in (server-side, one per browser)

| Field | Type | Constraint |
|---|---|---|
| `pending_digest` | text | 64 hex characters. `sha256(pending cookie token)`. |
| `login_name_digest` | text | 64 hex characters. `sha256(lowercased email)`. Used for DM-L3 and DM-L3w. |
| `cloud` | text | Exactly one of DM-C6. |
| `wrong_code_count` | integer | 0 to DM-L3. Reaching DM-L3 deletes the record. |
| `created_at` | UTC datetime | Set when Mist asks for a second factor. |
| `expires_at` | UTC datetime | `created_at + DM-L4`. |

The record holds no password, no code, and no Mist text.

### DM-F3 Operator session (server-side, one per browser)

| Field | Type | Constraint |
|---|---|---|
| `session_digest` | text | 64 hex characters. `sha256(session cookie token)`. |
| `mist_user_id` | text | 1 to 64 characters. From `getSelf` `id`. Required. |
| `account_email` | text | 3 to 320 characters. From `getSelf` `email`. Shown on the page. Server-side only. |
| `cloud` | text | Exactly one of DM-C6. |
| `grants` | list of DM-F5 | No count cap. Every verified grant is kept. |
| `discovery` | DM-F6 or none | Set after the first discovery call. |
| `worker` | process handle | Exactly one worker per session. |
| `handoff_dir` | path | `DATA_DIR/operator_exports/<random-worker-id>/`, where the identifier is random and is not the owner digest. Resolved and checked to lie under `DATA_DIR`. |
| `created_at`, `expires_at`, `last_used_at` | UTC datetime | `expires_at = created_at + ttl`. |
| `ttl_seconds` | integer | DM-S3 policy. |

### DM-F4 Login outcome (reply body)

| Field | Type | Constraint |
|---|---|---|
| `ok` | boolean | `true` only for `authenticated` and `logged_out`. |
| `reason` | text | One value from the reason set in `contracts/http-operator-auth.md`. Never a Mist body. |

### DM-F5 Organization grant

| Field | Type | Constraint |
|---|---|---|
| `org_id` | text | Matches `^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`. Duplicates are removed, and a direct entry wins. |
| `name` | text | 1 to 255 characters. Falls back to `org_id` when Mist gives no name. |
| `source` | enum | `direct` (from `privileges` with `scope == "org"`) or `msp` (from `listMspOrgs`). |
| `msp_id` | text or null | UUID form as above. Set only when `source == "msp"`. |

### DM-F6 Discovery result

| Field | Type | Constraint |
|---|---|---|
| `status` | enum | `complete` (grants read, at least one organization), `empty` (no grants at all), `refused` (any grant read refused). |
| `organizations` | list of DM-F5 | Empty unless `status == "complete"`. Every discovered organization is listed. No count cap. |
| `refusal_reason` | enum or null | `grant_list_refused`, `profile_refused`, `mist_unavailable`, or null. |
| `grant_count` | integer | 0 or more. |
| `generated_at` | UTC datetime | Set when the snapshot is created. |

A discovery error, a refused grant read, or an incomplete manifest refuses the whole snapshot. No partial list is published.

### DM-F7 Export request

| Field | Type | Constraint |
|---|---|---|
| `organization_ids` | list of text | One or more entries, up to the complete discovered list. Each matches DM-F5 `org_id`. Unique. Each must be in the session's discovered list, or `organization_not_granted` (HTTP 403) with no Mist call. |
| `formats` | list of enum | 1 to 3 entries. Each is `json`, `yaml`, or `csv`. Unique. |

The operator can select every discovered organization. There is no separate per-export organization limit. Discovery not yet read returns `discovery_required` (409). A valid request returns HTTP 202 with an export job (DM-J1). The request reply never carries files.

### DM-F8 Export file record

| Field | Type | Constraint |
|---|---|---|
| `filename` | text | Matches the existing `FILENAME_PATTERN`: `mist_org_license_history_\d{8}T\d{6}Z_[0-9a-f]{8}\.(json|yaml|csv)`. Generated by the server. |
| `format` | enum | `json`, `yaml`, or `csv`. Equal to the filename extension. |
| `owner_digest` | text | 64 hexadecimal characters, from SHA-256 of the opaque session token. Lookup key only. It is not the directory name. |
| `size_bytes` | integer | Exact positive size of the complete file, checked against the file on disk. No byte cap applies to export files. |
| `created_at` | UTC datetime | Set on write. |

An export that fails writes no record. Any partial file is removed before the reply.

### DM-F9 Worker handoff file

| Field | Type | Constraint |
|---|---|---|
| `file_name` | text | `handoff_<kind>_<8 hex>.json`, where `kind` is `discovery`, `compare`, or `snapshot`. |
| `size_bytes` | integer | 1 to 16777216 (16 MiB). Larger is refused with `handoff_too_large`. |
| `schema` | JSON object | Validated in the parent before use. Unknown keys are dropped. |

The worker writes it under the session `handoff_dir` only. The parent reads it and deletes it after use.

### DM-J1 Export job (server-side, one per accepted export request)

| Field | Type | Constraint |
|---|---|---|
| `job_id` | text | DM-C7.job_id format. Required. Unique per process. |
| `owner_digest` | text | 64 hexadecimal characters. Owner lookup key (DM-F8.owner_digest). It is not the directory name. |
| `status` | enum | `queued`, `running`, `complete`, `failed`, or `cancelled`. Terminal values: `complete`, `failed`, `cancelled`. |
| `organization_ids` | list of text | DM-F7.organization_ids, validated before the job is created. |
| `formats` | list of enum | DM-F7.formats, validated before the job is created. |
| `organization_count` | integer | Equal to the length of `organization_ids`, including the complete discovered list when selected. |
| `created_at` | UTC datetime | Set when the job is accepted (HTTP 202). |
| `started_at` | UTC datetime or null | Set when the worker lock is taken for the job. |
| `deadline_at` | (removed, see D27) | The enforced limit is the DM-L9 command deadline with its 30 s grace, measured from worker lock acquisition. |
| `finished_at` | UTC datetime or null | Set on any terminal status. Starts the DM-L8 retention. |
| `reason` | enum or null | Null for `complete`. For failures and cancellation: `export_incomplete`, `handoff_too_large`, `upstream_error`, `worker_unavailable`, `timeout`, or `job_cancelled`. `job_deadline_exceeded` is only a synchronous refusal mapping and is not a normal terminal job state (D28). |
| `files` | list of DM-F8 | Set only when `status` is `complete`. Each entry has `filename`, `format`, `size_bytes`, and `url`. |

```text
queued --worker lock taken--> running
running --all files written and validated (DM-F8)--> complete
running --read, validation, or handoff failure--> failed (reason)
running --command deadline (DM-L9 plus 30 s grace, from lock acquisition) passed--> cancelled (job_cancelled); worker and session closed, files removed (D28)
queued or running --logout or session expiry--> cancelled (job_cancelled), worker closed first
terminal --DM-L8 elapsed--> record removed
```

### DM-F10 Failure record (log, not stored)

| Field | Type | Constraint |
|---|---|---|
| `event` | enum | `sign_in_result`, `sign_in_refused`, `second_factor_refused`, `session_ended`, `session_expired`, `download_refused`, `export_result`, `job_cancelled`. |
| `reason` | text | A reason code from the sets in `contracts/`. |
| `client_address` | text | `request.remote_addr`. |
| `at_utc` | text | `YYYY-MM-DDTHH:MM:SSZ`. |

No email, password, code, token, digest, or Mist text is written.

## Reason codes

Login and session: `authenticated`, `logged_out`, `credentials_missing`, `invalid_input`, `login_rejected`, `mfa_required`, `mfa_rejected`, `second_factor_limited`, `not_verified`, `cloud_rejected`, `rate_limited`, `pending_expired`, `transport_insecure`, `csrf_expired`, `session_not_found` (absent, expired, logged-out, or revoked token; HTTP 401 for both absent and expired), `session_expired` (the worker lost its authentication during a request; D20), `worker_unavailable`, `worker_limit_exceeded`, `busy`, `timeout` (504 on the operator command path, D21), `cleanup_failed`, `invalid_session_lifetime`, `already_signed_in` (409, D23).

UI-only keys (never returned by the server): `sign_out_incomplete`, used when a logout clears the browser cookie but the server cleanup fails. `shared_environment_unavailable` is a retained client message key, not a server reason (D16).

Discovery: `grant_list_refused`, `profile_refused`, `no_managed_organizations`, `mist_unavailable`.

Export and download: `organization_not_granted`, `export_limit`, `discovery_required`, `export_incomplete`, `handoff_too_large`, `file_unavailable`, `job_in_progress`, `export_capacity`, `job_not_found`, `job_cancelled`, `job_deadline_exceeded`, `upstream_error`.

Mode: `invalid_credential_mode`, `invalid_worker_count`, `multiple_workers_detected`.

Profile lifetime: a malformed present `session_expiry` refuses sign-in with `invalid_session_lifetime`. The verified value uses integer minutes from 10 through 20160.

Pending decisions (resolved): `organization_not_granted` is HTTP 403 in code and in this record. Intentional: while an export job runs for the session, discovery and comparison return 409 `job_in_progress` at once. The earlier 503 `busy` wording for that case is withdrawn. `busy` (503) remains only for a worker lock wait that times out for a non-job caller.


## State transitions

```text
signed_out --valid password, no MFA--> signed_in
signed_out --valid password, MFA asked--> mfa_pending (pending cookie set)
mfa_pending --password + correct code--> signed_in (pending deleted)
mfa_pending --wrong code, count < DM-L3--> mfa_pending (count + 1)
mfa_pending --wrong code, count == DM-L3--> signed_out (pending deleted, login name refused DM-L3w)
mfa_pending --DM-L4 elapsed--> signed_out (pending deleted)
signed_in --logout--> signed_out (export jobs cancelled, worker closed, then the session directory deleted)
signed_in --session lifetime reached (effective lifetime)--> session_expired (export jobs cancelled, worker closed, then the session directory deleted)
any --server restart--> signed_out (no persistence)
```

## Store rules

- **DM-S1 Ownership**: One digest maps to one session. A session's worker, grants, discovery, and directory belong to that session only. No lookup falls back to another session or to the shared session.
- **DM-S2 Bounded lookup**: Expired sessions are never returned. A lookup deletes an expired session and closes its worker.
- **DM-S3 Limit and policy**: `OPERATOR_SESSIONS_MAX = 10` live sessions. A pending sign-in that has passed the password step counts against the same limit, and the count is reserved atomically before the worker starts. The eleventh open is refused with `worker_limit_exceeded` (HTTP 503) and no active operator is evicted. Configured TTL: env `MISTHELPER_OPERATOR_SESSION_TTL_SECONDS`, default 28800 s, bounds 900 to 43200 s. An invalid value stops startup. Profile cap: the verified `session_expiry` field of `GET /api/v1/self` is an integer in minutes (10 to 20160, read-only; `documentation/mist-api-openapi31json.json`). Missing field: effective lifetime is the configured TTL. Present and malformed: refuse the sign-in. Present and valid: effective lifetime is `min(configured TTL, session_expiry * 60)`. The HTTP cookie and `expires_at` use the effective lifetime. The sweeper runs every 60 s. Live-account confirmation remains V-L3 and V-L7 (user only).
- **DM-S4 Refusal at the limit**: At the limit, a new open is refused. The store does not evict or close any active session. Reservation is atomic, so two concurrent opens cannot exceed the limit.
- **DM-S5 Clock**: All timestamps are UTC. The clock is injected for tests.
