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

The table shows usage, entitlement, inventory, and request status.
License cells show `used / entitled`.
A failed request stays visible. It does not appear as zero use.
Valid sparse count maps use zero for an absent type. Missing maps remain unavailable.
Total devices includes APs, switches, and gateways only.

Use **Add manual organization** to add a local comparison row.
Enter manual usage and entitlement in their separate fields.
The portal derives manual total devices from the three inventory counts.
Manual rows and purchased amounts stay in the current browser session.
They are not sent to a database.

Enter purchased licenses once for the complete comparison.
Select **Calculate remaining** to subtract aggregate entitlement from the purchase pool.
For example, purchases `4`, entitlement `5`, and usage `3` produce remaining `-1`.
Usage does not change this calculation.

For this comparison, each `SUB-AI` purchase contributes one `SUB-MAN`, `SUB-VNA`, `SUB-AST`, `SUB-ENG`, and `SUB-PMA` license.
Direct purchases add to the matching component.
The `SUB-AI` column remains independent.
This convention matches the source comparison. It does not redefine Mist consumption or entitlement.

After a comparison, purchase changes calculate against its existing snapshot without another Mist request.
Select **Compare** to read current Mist values again.
Changed selections or manual rows require another comparison before export.
Unavailable entitlement produces unavailable remaining counts.
An explicit zero purchase is valid. An empty purchase field does not calculate that type.

Select **Export CSV** to save the comparison. Comparison export remains synchronous. History export uses background processing.
The CSV contains the visible organization rows, `TOTAL`, and the calculated `REMAINING` row.
It preserves readable inventory columns and license pairs rather than nested endpoint objects.
The exporter validates the table, preserves quoted names, neutralizes formulas, and retains license pairs as text.
The comparison is an operator-prepared report, not a signed record of cloud responses.

The export includes the source attribution. Read [the attribution and license terms](licensing-comparison-attribution.md).

The purchase workflow uses browser state version `misthelper.licensingComparison.v2`.
Earlier version-one data remains in its previous storage entry.
The portal does not silently combine previous per-organization purchases into a global pool.

### Source parity and retained improvements

The comparison reference is `jmorrison-juniper/MistOrgLicensingComparison` revision `c1112220ea97653a250b433f6ddde23e7efcca80`.
Complete-data fixtures preserve its aggregate entitlement and five-component bundle convention.
The target retains explicit failures, escaped text, formula protection, private exports, and isolated accounts.
It also retains manual rows after another comparison and derives consistent manual device totals.

MSP discovery uses `listMspOrgs` and validated SDK continuation.
Malformed rows, duplicate identifiers within one MSP snapshot, invalid links, and later-page failures refuse a complete result.
The portal does not substitute `searchMspOrgs`, because that search excludes organizations without claimed devices.
The portal also requires valid paging headers and matching row counts before it declares discovery complete.
If Mist omits this evidence, discovery fails explicitly. An empty response has the same requirement.
The exact live endpoint's header behavior remains unverified. Report a refusal to the administrator instead of treating it as zero organizations.

### MSP organization completeness

The portal reads each MSP grant one page at a time. A read succeeds only when its pages form one complete sequence.

- The first page must be page 1. Each later page must be the next page number.
- The limit and total must stay the same on every page.
- The rows from all pages must add up to the total at completion.
- A profile grant with a malformed identifier stops discovery. The portal does not skip that grant.

When any rule fails, the portal refuses the grant read.
It shows an error and lists no organizations from that grant.
The comparison stops before any license read when discovery reports an error.
History exports retain discovery errors and refuse selections absent from the returned choices.

These checks prove that the received pages agree with one another. They do not prove an atomic Mist snapshot. A change that Mist makes during the read can still produce pages that no single server state produced.

The portal does not claim that Mist sends paging headers on the MSP organization list. The installed OpenAPI specification does not document those headers. A list without the headers is refused, including an empty list.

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
