# Licensing comparison

The licensing pages use your browser's Mist account by default. They do not use the server account after a failed sign-in.

## Sign in

1. Open `/license-history` or `/license-comparison` over HTTPS.
2. Select the regional cloud that holds your Mist account.
3. Enter your work email and password in the browser form.
4. Select **Sign in**.
5. If Mist requires a second-factor code, enter your password and the current code again.

The form clears the password and code after submission. Do not send credentials through chat, an issue, or a support log.

This form supports Mist password accounts and their second-factor codes. It does not redirect to an external SSO identity provider.

The page shows the signed-in account. Another browser has a separate account session and separate export files.

The portal detects MSP grants from your account. You do not need a separate MSP switch.

Select **Sign out** to end your session. An expired session requires another sign-in. Neither condition selects the server account.

If this browser already has a live session, another sign-in is refused. Select **Sign out** before you change accounts.

Local development permits HTTP only when the actual client connection comes from the same computer. A remote connection requires HTTPS.

The sign-in applies to licensing pages only. Other portal operations can still use the server account.

## Export organization licensing records

1. Open `/license-history`.
2. Review every organization in the discovered list.
3. Clear each organization that the export must exclude.
4. Select JSON, YAML, CSV, or all three formats.
5. Start the export.

The page reports progress while the export runs. Download links appear only when the complete export succeeds.

History reads have a 900-second execution limit, with 30 seconds for the parent to receive the result.
Time in the bounded queue does not consume that execution limit.

Discovery has a 60-second execution limit. If a provider rate-limit wait reaches that limit, the server ends the account session.
Wait for the provider limit to end before another sign-in.

The selected list has no separate organization-count limit. A server resource limit produces an explicit refusal, not a shorter export.

A refused MSP grant list is an error. It does not mean that the account has no organizations.

The export includes the license records that Mist returns, including available order numbers, dates, amendments, consumption, and raw fields.
It preserves absent values rather than inventing them.

The export is a current snapshot. It does not reconstruct past consumption or license states that Mist does not return.

Each export format uses the same collected snapshot. A deselected organization receives no licensing read.

Downloads belong to the browser session that created them. Logout, expiry, or a portal restart can make those files unavailable.

The shared data browser and operation output list exclude private licensing files, including temporary transfer files.

## Compare organizations

Open `/license-comparison`. Select organizations, then select **Compare**.

The page shows license use, site use, inventory, and request status. A failed request stays visible. It does not appear as zero use.

Use **Add manual organization** to add a local comparison row. Manual rows and purchased amounts stay in the current browser session.
They are not sent to a database.

Select **Export CSV** to save the comparison. Comparison export remains synchronous. History export uses background processing.

The export includes the source attribution. Read [the attribution and license terms](licensing-comparison-attribution.md).

## Sign-in messages

The portal shows a plain-language message for each reason. Use this table to identify the required action.

| Reason | Cause and action |
|---|---|
| `login_rejected` | Mist refused the credentials. Check the email and password before another attempt. |
| `mfa_required` | Mist requires a second-factor code. Enter your password and current code again. |
| `mfa_rejected` | Mist refused the code. Enter your password and current code again. |
| `second_factor_limited` | Repeated codes failed. Wait for the displayed limit before another attempt. |
| `rate_limited` | Repeated sign-in attempts failed. Wait before another attempt. |
| `already_signed_in` | This browser already has a live account session. Select **Sign out** before you change accounts. |
| `cloud_rejected` | Mist did not accept the selected cloud. Select the cloud that holds your account. |
| `csrf_expired` | The form token expired. Reload the page before another sign-in. |
| `transport_insecure` | The remote connection does not use HTTPS. Use HTTPS. |
| `session_expired`, `session_not_found` | The browser has no usable account session. Sign in again. |
| `worker_unavailable`, `busy`, `timeout` | The isolated account worker cannot complete the request. Wait, then retry. |
| `mist_unavailable` | Mist cannot complete sign-in. Wait before another attempt. |
| `not_verified` | Mist could not verify the account. Check the credentials and cloud. |
| `grant_list_refused` | Mist refused an MSP grant list. Ask your administrator to confirm the MSP grant. |
| `profile_refused` | Mist refused the profile. Sign in again. |
| `no_managed_organizations` | The account has no granted organizations. Ask your administrator to confirm access. |
| `worker_limit_exceeded` | Ten account sessions or pending sign-ins already use the server. Wait for a session to end. |
| `cleanup_failed` | Server cleanup failed. Sign-in did not finish, or the previous session ended. Notify the portal administrator. |
| `organization_not_granted` | The selection contains an organization outside the account's discovered list. Reload the list and select again. |
| `handoff_too_large` | The control data exceeds a server data limit. No record is silently removed. |
| `export_incomplete`, `upstream_error` | At least one required read failed. No complete export is available. |
| `discovery_required` | The browser has no discovery snapshot. Reload the organization list. |
| `file_unavailable`, `job_not_found` | The result is absent, expired, or belongs to another browser. Start another export. |
| `logged_out` | The browser session ended. Sign in to read organizations again. |
| `job_in_progress`, `export_capacity` | An export or the server queue is busy. Wait before starting another export. |
| `job_deadline_exceeded` | The export exceeded its execution limit. No complete export is available. |

## Server settings

| Setting | Default | Meaning |
|---|---|---|
| `MISTHELPER_LICENSING_CREDENTIAL_MODE` | `operator` | Each browser signs in with its own account. Set `shared_environment` explicitly for the server account workflow. |
| `MISTHELPER_OPERATOR_SESSION_TTL_SECONDS` | `28800` | Maximum session lifetime in seconds. The permitted range is 900 through 43200. |
| `WEB_CONCURRENCY` | `1` | Operator mode requires one application worker process because account sessions are process-local. |

Shared mode displays a server-account label. It does not create an operator session.
If the server session is unavailable, the page returns HTTP 503. Ask the portal administrator to check its settings.

If Mist supplies the profile's `session_expiry`, the shorter lifetime applies. Mist reports this value in minutes.
An invalid profile lifetime refuses sign-in.

These settings do not change CLI authentication. CLI and SSH sessions retain their existing account and token workflows.

If the worker times out, the portal ends the account session and cancels its export jobs.
It deletes the private files and refuses later status requests. Sign in again before another export.

### Encrypted access to a local container

A published container port can report a non-loopback peer, even when the browser uses `localhost`.
Use HTTPS or an SSH connection that forwards the portal port. Do not trust a forwarded address header.

```powershell
ssh -N -L 127.0.0.1:9601:127.0.0.1:8055 -p 2200 misthelper@127.0.0.1
```

Keep the SSH connection open. Open `http://127.0.0.1:9601/license-history` in the browser.
SSH encrypts the connection to the container. The application receives the request through its loopback interface.

Live MSP sign-in requires an account test in the browser. Mocked tests do not establish that a specific account or regional cloud permits sign-in.
