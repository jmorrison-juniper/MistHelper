# UI contract: sign-in panel and sentences

Plain language for junior NOC engineers (constitution, audience standard). One sentence per failure. Each sentence names the next action. The text is rendered with `textContent`, never `innerHTML`.

## States

| `state` | Panel shown | Controls |
|---|---|---|
| `signed_out` | Sign-in form (email, password, cloud, optional two-factor code) | Submit. Organization list hidden. |
| `mfa_pending` | Same form, with the second-factor step text (sentence S2). Password field cleared on each reply. | Submit (password and code again) |
| `signed_in` | Account line "Signed in as `<account_email>`" and a sign-out button. Organization list and export shown. | Sign out, select, export |
| `session_ended` | Sign-in form with sentence S9 | Submit |
| `shared` | No form. Label "Shared environment session. Data comes from the server's configured Mist account, not from your sign-in." | Export as today |

## Form rules

- Fields: `email` (`type=email`, `autocomplete=username`), `password` (`type=password`, `autocomplete=current-password`), `cloud` (`select`, options from `cloud_hosts`, labels from the short names), `two_factor` (`inputmode=numeric`, `autocomplete=one-time-code`, optional).
- The password field is cleared after every submission, success or failure. No password is kept in browser storage, cookies, or the DOM after the reply.
- The form is not shown on an insecure non-loopback connection. The page shows S8 instead.
- Submit is disabled while the request is running.

## Sentences

The sentence text is owned by one document: `documentation/licensing-comparison.md#sign-in-messages`. This contract does not copy it. The table below maps each sentence ID to its `reason` value only, so the UI and the guide use the same key.

| ID | `reason` values |
|---|---|
| S1 | `login_rejected` |
| S2 | `mfa_required` |
| S3 | `mfa_rejected` |
| S4 | `second_factor_limited` |
| S5 | `rate_limited` |
| S6 | `cloud_rejected` |
| S7 | `csrf_expired` |
| S8 | `transport_insecure` |
| S9 | `session_not_found` (absent, expired, logged-out, or revoked token) |
| S10 | `worker_unavailable`, `busy`, `timeout` |
| S11 | `not_verified` |
| S12 | `grant_list_refused` |
| S13 | `profile_refused` |
| S14 | `no_managed_organizations` (not an error) |
| S15 | `mist_unavailable` |
| S16 | `organization_not_granted` |
| S17 | `export_limit` |
| S18 | `export_incomplete` |
| S19 | `discovery_required` |
| S20 | `file_unavailable` |
| S21 | `shared_environment_unavailable` |
| S22 | `logged_out` |
| S23 | `job_in_progress`, `export_capacity` |
| S24 | `job_deadline_exceeded` |
| S25 | `worker_limit_exceeded` | Too many operator sessions are in use on this server. Wait a few minutes, then try again. |
| S26 | `cleanup_failed` | The server could not finish cleaning up, so no sign-in was completed. Wait one minute, then try again. If the problem continues, ask the portal administrator to check the server. |
| S27 | `sign_out_incomplete` (UI-only, never returned by the server) | You are signed out in this browser, but the server could not finish cleaning up your session. If the problem continues, ask the portal administrator to check the server. |
| S28 | `already_signed_in` (HTTP 409) | This browser already has a signed-in account. Sign out before signing in to another account. |

S28 is the exact text in `operator_sign_in.js`. The server returns `already_signed_in` (409) for a second sign-in while a live session cookie exists in the same browser. It starts no worker, does not overwrite the live cookie, and keeps the first session working (D23). A stale, expired, or unknown cookie does not block sign-in. Named evidence: `tests/unit/mist_access_auth_operator/login/test_operator_web.py` (`test_a_stale_or_unknown_cookie_still_allows_sign_in`, `test_a_failed_password_with_a_live_cookie_does_not_close_the_working_session`, `test_real_worker_second_sign_in_opens_no_second_worker_and_keeps_the_first`) and `tests/e2e/web_portal/licensing_comparison/operator_journeys/test_second_sign_in.py::test_stale_tab_second_sign_in_is_refused_and_keeps_the_first_session`.

S25 to S27 sentences are the exact text in `operator_sign_in.js`. Their HTTP statuses are 503 (`worker_limit_exceeded`) and 500 (`cleanup_failed`). `sign_out_incomplete` is set by the page when a logout reply reports `cleanup_failed`, after the browser cookie is cleared.

Reason codes that the code set uses but the canonical document does not yet explain (`mist_unavailable`, `export_capacity`) need an entry in that document before the UI maps them. The three UI sentences S25 to S27 are defined in this contract. Add the canonical entries in `documentation/licensing-comparison.md` by reference, not here. The former S15 (`too_many_organizations`) was removed because no organization-count cap exists.

The sentence test (T033) checks this mapping, and it checks the text in the canonical document. Do not duplicate the message text in another guide (FR-039, FR-040, SC-009).


## Page placement

- `license_history.html` and `licensing_comparison.html`: the sign-in panel at the top of the page, a sign-out button in the header when `signed_in`, and one link "Sign in with a Mist account" that scrolls to the panel.
- `web_portal/templates/operations.html`: one link in the content block, "Licensing history needs a Mist account sign-in. Sign in here." It points to `/license-history`. No navbar change in this slice.

## Accessibility

- Each sentence is in a `role="alert"` (errors) or `role="status"` (information) element.
- Focus moves to the sentence after a failed submission.
- The cloud select and each field have a visible label.
