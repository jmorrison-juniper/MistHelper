# Feature Specification: Repair MSP sign-in

**Feature Branch**: `20261217-221749-fix-msp-signin`

**Created**: 2026-12-17

**Status**: Draft

**Input**: Repair the operator sign-in failure, align the cloud selector, and show the second-factor field only after a challenge.

## User Scenarios & Testing

### User Story 1 - Complete a second-factor challenge (Priority: P1)

An operator signs in once and enters a code only when Mist requests it.

**Why this priority**: Operators cannot use the licensing pages without a valid sign-in.

**Independent Test**: Simulate an account that requires a code and complete the same challenge.

**Acceptance Scenarios**:

1. **Given** a signed-out operator, **When** the page opens, **Then** no second-factor field appears.
2. **Given** Mist requests a code, **When** the operator submits that code, **Then** the original challenge is completed without a second password login.
3. **Given** Mist does not request a code, **When** the password is accepted, **Then** sign-in completes without a code prompt.

### User Story 2 - Understand a refusal (Priority: P1)

An operator sees an accurate message when a sign-in cannot finish.

**Why this priority**: A service failure must not be reported as a wrong code.

**Independent Test**: Simulate a rejected code and an upstream service failure separately.

**Acceptance Scenarios**:

1. **Given** Mist answers the code step with HTTP 401, **When** the code step fails, **Then** the page reports that the code could not be confirmed, does not claim the code was wrong, and keeps the challenge open within the attempt limit.
2. **Given** a service or transport failure, **When** the code step fails, **Then** the page does not claim that the code was wrong.

### User Story 3 - Select the cloud (Priority: P2)

An operator selects the cloud from a control aligned with the other sign-in fields.

**Why this priority**: A clear control prevents an incorrect cloud choice.

**Independent Test**: Inspect the sign-in form at desktop and mobile widths.

**Acceptance Scenarios**:

1. **Given** the sign-in form, **When** the page opens, **Then** the cloud label and selector align with the email and password fields.

### Edge Cases

- An expired, canceled, replaced, or failed challenge must release its resources.
- An early session close must release its browser-retention entry only after worker and folder cleanup succeeds.
- A second-factor cleanup retry must not consume the login failure limit.
- A separate worker cleanup failure must not remove a live second-factor challenge from the browser.
- A canceled password or code request must keep a session cleanup retry handle when release fails.
- A browser must be able to retain every session that the operator session store accepts.
- A completed cleanup retry must not be reported as an incomplete cleanup.
- A second browser cannot use another browser's pending challenge.
- Two portal ports on one host cannot overwrite or delete each other's authentication or cleanup cookies.
- A failed cleanup must not make a different browser's sign-out fail.
- A sign-out must not report completed cleanup while its challenge release remains incomplete.
- Concurrent code submissions cannot bypass the existing attempt limit.
- Secrets and upstream response bodies must not enter logs, URLs, or user-facing errors.
- A wrong code must not authenticate an operator.

## Requirements

### Functional Requirements

- **FR-001**: The form MUST show a second-factor control only after Mist requests a code.
- **FR-002**: The code MUST complete the same pending Mist challenge, without a new password request.
- **FR-003**: The pending challenge MUST remain private to its browser and expire within a bounded time. Every operator authentication and cleanup cookie name MUST derive from the validated configured portal port, never from `Host` or forwarded headers. Browser IndexedDB state remains scoped to the portal origin.
- **FR-004**: An expired, canceled, or failed challenge MUST release its worker and private resources. A verified challenge MUST transfer them to the operator session. An incomplete release MUST keep a bounded retry handle, MUST NOT grant authentication, and MUST be reported without affecting another browser.
- **FR-005**: The system MUST NOT report a confirmed code refusal from an HTTP 401 alone, because Mist uses that status both for an incorrect code and for no active login. A 401 MUST map to the generic `code_not_confirmed` outcome, which keeps the challenge within the bounded attempt count. Other failures MUST map to a service or transport outcome.
- **FR-006**: The existing sign-in, session, cross-site request, and code-attempt protections MUST remain effective.
- **FR-007**: The cloud selector MUST align with the other fields at desktop and mobile widths.
- **FR-008**: Automated tests MUST use synthetic accounts and MUST NOT write to Mist.
- **FR-009**: Successful session cleanup MUST remove only its matching browser-retention entry. Failed cleanup MUST keep that entry for retry.
- **FR-010**: A second-factor result with a cleanup retry handle MUST count as neutral against login-attempt limits.
- **FR-011**: A password response with a separate worker cleanup handle MUST preserve any live second-factor challenge cookie.
- **FR-012**: If a canceled password or code request cannot release its verified session, the response MUST keep a cleanup-only retry cookie and MUST NOT set a session cookie.
- **FR-013**: The browser retention bound MUST allow each browser to retain as many session tokens as the operator session store accepts.
- **FR-014**: If a one-shot sign-in fails but its immediate cleanup retry succeeds, the result MUST report a worker failure, not an incomplete cleanup.
- **FR-015**: The expiry sweep MUST retry failed pending-challenge releases without another request from the owning browser.

### Mist Cloud Transport Requirements

Use the existing `mistapi` login and self methods and the SDK second-factor method.
Verify the SDK session and response contract with synthetic HTTP responses.
The operator session MUST start only after a successful SDK second-factor response and an identity check with `two_factor_passed is True`. A 401 response MUST NOT authenticate an operator.
Verify failure safety, challenge ownership, resource cleanup, and secret redaction.
Do not introduce a direct HTTP client.

### Key Entities

- **Pending challenge**: A bounded, browser-owned authentication attempt that has not passed the second factor.
- **Verified session**: An authenticated operator session with a verified Mist identity.

## Success Criteria

### Measurable Outcomes

- **SC-001**: In a simulated challenge, one password request and one code request complete sign-in.
- **SC-002**: The initial form shows zero second-factor fields. The challenge form shows one.
- **SC-003**: Simulated service failures never produce a confirmed wrong-code message.
- **SC-004**: Desktop and mobile tests verify cloud selector alignment and visible controls.
- **SC-005**: Tests verify cleanup, isolation, attempt limits, and secret protection.
- **SC-006**: Tests verify that each operator cookie is scoped to its configured portal port.
- **SC-007**: A successful early session close frees one browser-retention slot, while failed cleanup keeps that slot.
- **SC-008**: A second-factor cleanup retry does not increase the credential-failure count.
- **SC-009**: A live challenge remains usable after a separate worker cleanup failure.
- **SC-010**: A canceled sign-in with failed session cleanup sets no session cookie and keeps a retry cookie.
- **SC-011**: One browser can retain all session tokens allowed by the operator session store.
- **SC-012**: A one-shot sign-in never reports incomplete cleanup after its immediate retry succeeds.
- **SC-013**: A synthetic failed challenge release succeeds on a later expiry sweep without browser activity.

## Assumptions

- Mist password accounts remain the supported authentication method.
- The portal does not support external SSO redirects in this change.
- A synthetic challenge can verify behavior without a live account.
- The access log records the two reported HTTP 401 results but not their upstream cause.
- Pending-challenge and sign-out state is process-local. It cannot cancel an in-flight attempt on another worker process. The deployed container runs one Gunicorn worker with four threads, so all requests share that state. A multi-worker deployment would need shared state first.
