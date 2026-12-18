# Implementation Plan: Repair MSP sign-in

**Branch**: `20261217-221749-fix-msp-signin` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

## Summary

Preserve the original isolated Mist session for the second-factor challenge.
Present the code field only after a challenge.
Align the cloud selector with the other controls.
Scope all operator authentication and cleanup cookies to the configured portal port.
The reported live failure has no confirmed upstream cause.

## Technical Context

**Language/Version**: Python 3.15 and browser JavaScript.

**Primary Dependencies**: mistapi 0.64.x, Flask, and Playwright.

**Storage**: Bounded private operator workers and browser-bound challenge state.

**Testing**: Synthetic pytest unit, integration, and Playwright browser tests.

**Target Platform**: Windows, macOS, and Linux. The portal also runs in Podman.

**Project Type**: Web portal with an isolated authentication worker.

**Performance Goals**: Preserve the existing worker capacity, timeout, and rate limits. The worker client supports a 930-second caller deadline for a 900-second licensing history export and 30 seconds of grace.

**Constraints**: Do not perform live Mist configuration writes or expose secrets.

**Scale/Scope**: The shared sign-in form and operator authentication lifecycle.

Cookie names derive from the validated `PORTAL.web_port` setting. Request headers do not select a cookie namespace.
The session service removes a retained browser token only after worker and folder cleanup succeed.
An MFA cleanup retry counts as neutral because it cannot confirm the code result.
The browser retention bound matches the operator session capacity so sign-out can recover every accepted session.
Canceled sign-ins keep failed session releases in the dedicated cleanup cookie and never set a session cookie.
A password cleanup response preserves a live challenge cookie. A completed one-shot cleanup retry reports a worker failure, not an open cleanup.

## Constitution Check

- The feature uses the managed numeric specification route.
- Existing source packages and process folders have more than five children.
  This change adds no unrelated child there. Future work must reduce that debt incrementally.
- The changelog adds one issue-specific fragment.
- Existing long functions must not grow without a focused extraction.
  Future work must reduce their structural debt incrementally.
- REST calls must use a working mistapi method.
  Synthetic SDK contract tests must prove cookie continuity and failure classification.
- Browser ownership, cross-site request protection, capacity, timeouts, cleanup, and redaction remain mandatory.
- Test artifacts remain under `test-artifacts/`. Product data remains under `data/`.
- Use a Conventional Commit subject and complete local gates before a pull request.

**Gate status** (verified on the current change; no live Mist call was made):

- Passed: 613 operator unit tests plus the hierarchy guard, with 1 skipped; 28 licensing operator E2E tests; 160 licensing-comparison integration tests.
- Passed: Ruff, Black, complexity, compileall, Bandit, full mypy, pip-audit, and the test-quality preflight.
- Synthetic SDK tests cover the transport decision, the 401 mapping, and the `two_factor_passed` check.
- Unresolved: one earlier full operator run reported a failure in `test_close_interrupts_an_active_export_promptly`, and its traceback was not captured. A later full run and five isolated repetitions passed. Issue #5296 records this as non-reproducible. The single-run report is not explained and stays open in this record.
- Tracked formatting and complexity findings: issues #5294 and #5295. The local gates above pass, but GitHub still shows both issues as open.
- Blocking deployment: issue #5288 (sign-out can report success while a challenge release is incomplete) and issue #5289 (sign-out can race an operator password sign-in). Both are open.
- Known limitation: process-local state cannot cancel an in-flight attempt on another worker process. The deployed container uses one Gunicorn worker with four threads.
- Pending: T020 needs a live account-owner sign-in, which no automated check can perform.


## Project Structure

```text
src/mist/access/auth/operator/        Operator login, session, and worker lifecycle
src/interfaces/portals/licensing_comparison/  Shared sign-in UI
tests/unit/mist_access_auth_operator/ Synthetic worker and service tests
tests/e2e/web_portal/licensing_comparison/    Browser journeys
documentation/licensing-comparison.md         Operator instructions
```

The implementation stays in the existing operator authentication and licensing portal packages.
Supporting feature records stay under `design/`.

## Complexity Tracking

The existing worker architecture owns process isolation and cleanup.
The change extends that architecture rather than adding a second authentication transport.

The browser cancellation table is process-local and holds a bounded number of in-flight attempts.
It binds attempts to a browser identity cookie.
The identity, session, pending-challenge, and cleanup cookies use the same configured-port namespace.
Synthetic tests cover cancellation at response delivery and simultaneous first page loads.

The existing `PendingSignInStore`, `OperatorSignInHandler`, `OperatorWorker`,
`WorkerClient`, and `OperatorSessionService` classes exceed the five-method limit.
The existing `OperatorSignInHandler._password_step` exceeds the 25-line limit.
In separate incremental changes, extract cohesive lifecycle responsibilities from each class.
Extract the password-step result handling from `_password_step` in a separate change.
