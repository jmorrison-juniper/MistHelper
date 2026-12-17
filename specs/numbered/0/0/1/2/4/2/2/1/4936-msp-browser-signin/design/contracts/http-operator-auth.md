# HTTP contract: operator sign-in and sign-out

Owner blueprint: `src/mist/access/auth/operator/login/web.py` (delivered by the #5087 backend handover, item H13). Prefix `/operator`. Registered from the licensing record hook, not from `web_portal/app.py`.

## Common rules

- Every response carries `Cache-Control: no-store`.
- Every POST is covered by the portal-wide CSRF protection (`SecurityMiddleware`). The client sends the token in header `X-CSRFToken` from the page `<meta name="csrf-token">`.
- The existing IP allowlist runs first for every route (`SecurityMiddleware`). No new access control is added.
- Bodies are JSON replies with `ok` and `reason` only. No reply carries a Mist body, a token, an email, or a digest.
- Cookies: `HttpOnly`, `SameSite=Strict`, `Path=/`. `Secure` is set only when `request.is_secure` is true. There is no `__Host-` prefix, because loopback HTTP cannot carry `Secure`.

## POST /operator/login

Request: form-encoded fields `email`, `password`, `cloud`, and optional `two_factor` (DM-F1).

Transport check, first: when `request.is_secure` is false and `request.remote_addr` is not loopback (DM-C5), return 403 `transport_insecure`. No worker starts.

| Status | `reason` | When | Cookies |
|---|---|---|---|
| 200 | `authenticated` | Mist accepted the password and any code, and the identity check passed | Sets `misthelper_operator` (session). Deletes the pending cookie. |
| 400 | `csrf_expired` | CSRF token missing or wrong | None |
| 400 | `invalid_input` | DM-F1 field constraint failed | None |
| 400 | `credentials_missing` | Empty email or password | None |
| 400 | `cloud_rejected` | `cloud` outside DM-C6, or `get_cloud()` differs after `set_cloud` | None. Deletes any pending record. |
| 401 | `login_rejected` | Mist refused the email or password. Same reply for unknown and wrong accounts. | None |
| 401 | `mfa_required` | Mist asked for a second factor and no code, or the code did not pass | Sets `misthelper_operator_pending` (new pending record, DM-F2). Creates no session. |
| 401 | `mfa_rejected` | Mist refused the code. The pending record stays while `wrong_code_count < 3`. | Keeps the pending cookie |
| 401 | `not_verified` | Identity check failed (non-200 self, missing `id` or `email`, a two-factor challenge still open) | None |
| 403 | `transport_insecure` | See above | None |
| 429 | `rate_limited` | DM-L1 or DM-L2 reached | None |
| 429 | `second_factor_limited` | DM-L3 reached: the pending record is deleted and the login name is refused for DM-L3w | Deletes the pending cookie |
| 503 | `worker_unavailable` | The worker did not start, or the process exited | None |
| 503 | `busy` | The worker lock was not free within its deadline for a login. A running export job returns `job_in_progress` (409) instead. | None |
| 409 | `already_signed_in` | A live session cookie exists in this browser. No worker starts, and the live cookie is not overwritten (D23). | None. The first session stays usable. |
| 504 | `timeout` | The worker missed its 60 s deadline. The worker is closed (D21). | None |
| 503 | `worker_limit_exceeded` | Ten live sessions, with pending opens counted, already exist. No active operator is evicted (DM-S3). | None |
| 500 | `cleanup_failed` | Cleanup of a failed open raised `OperatorCleanupError` (DM-S4). | Partial state is removed on a best-effort basis |

Rules that the handler enforces:

- The second submission must repeat the password. A pending record matches only when the lowercased email digest equals `login_name_digest`. A mismatch deletes the pending record and treats the request as a new attempt.
- The wrong-code count is changed only after a Mist code refusal, not after a password refusal.
- A success clears the failure counters for the login name and the client address.
- Each failure calls `record_failure` for the login name and for the client address.

## POST /operator/logout

No request fields. Clears the session and pending cookies.

| Status | `reason` | Effect |
|---|---|---|
| 200 | `logged_out` | Order: cancel the session's export jobs (DM-J1 to `cancelled`), close the worker, delete the session's private directory (export and handoff files), then delete the session record. Shared historical files are never touched. Unknown or missing cookies are a no-op with the same reply. |

Both cookies are deleted with the same `Path`, `SameSite`, and `HttpOnly` attributes.

## Removed from this slice

- `GET /operator/orgs/<org_id>/sites`. It is not used by licensing. Not registered. Its worker operation is not on the allowlist for this slice.

## Session state read (used by licensing pages)

Served by the licensing blueprint, not the operator blueprint. Defined in `contracts/licensing-routes.md` as `GET /license-history/state`.
