# Tasks: Repair MSP sign-in

**Input**: [spec.md](spec.md), [plan.md](plan.md), and the documents under `design/`.

## Phase 1: Setup

- [x] T001 Restore the isolated Python environment for `pyproject.toml` (delivered: pyproject.toml).

## Phase 2: Foundational

- [x] T002 Prove the SDK challenge and response contract with synthetic HTTP in `tests/unit/mist_access_auth_operator/login/test_sdk_login_contract.py` (delivered: tests/unit/mist_access_auth_operator/login/test_sdk_login_contract.py).
- [x] T003 Define bounded worker ownership and browser challenge transitions in `src/mist/access/auth/operator/sessions/operator_sessions.py` (delivered: operator_sessions.py, sessions/browser_attempts/, and login/login_policy.py; covered by the verified unit and integration tests).

## Phase 3: User Story 1 - Complete a second-factor challenge

**Goal**: Complete the original challenge without sending the password again.

**Independent test**: A synthetic provider accepts a code only for the original session.

- [x] T004 [US1] Test the worker challenge, verification, and failure cleanup in `tests/unit/mist_access_auth_operator/worker/test_operator_worker.py` (delivered: tests/unit/mist_access_auth_operator/worker/test_challenge_worker.py).
- [x] T005 [US1] Preserve and complete the challenged worker in `src/mist/access/auth/operator/worker/worker.py` (delivered: src/mist/access/auth/operator/worker/worker.py).
- [x] T006 [US1] Bind, expire, limit, and release pending workers in `src/mist/access/auth/operator/sessions/operator_sessions.py` (delivered: operator_sessions.py, session_store.py, and login/web.py; cleanup failures keep bounded browser retry handles).
- [x] T007 [US1] Route a browser-bound code submission in `src/mist/access/auth/operator/login/web.py` (delivered: login/web.py; synthetic tests cover sign-out during password and code requests).
- [x] T008 [US1] Show the code stage only after a challenge in `src/interfaces/portals/licensing_comparison/templates/operator_account.html` and `src/interfaces/portals/licensing_comparison/static/operator_sign_in.js` (delivered: src/interfaces/portals/licensing_comparison/static/operator_sign_in.js).
- [x] T009 [US1] Test secret clearing, challenge visibility, and code-only submission in `tests/e2e/web_portal/licensing_comparison/operator_journeys/test_operator_sign_in.py` (delivered: tests/e2e/web_portal/licensing_comparison/operator_journeys/test_operator_sign_in.py).

## Phase 4: User Story 2 - Understand a refusal

**Goal**: Distinguish a confirmed code refusal from an unknown service failure.

**Independent test**: Synthetic code refusal and server failure produce different safe results.

- [x] T010 [US2] Test code, rate limit, timeout, and upstream failures in `tests/unit/mist_access_auth_operator/login/test_operator_login_wrapper.py` (delivered: tests/unit/mist_access_auth_operator/login/test_operator_login_wrapper.py).
- [x] T011 [US2] Classify only verified SDK responses in `src/mist/access/auth/operator/login/sdk_login.py` and `src/mist/access/auth/operator/login/web.py` (delivered: src/mist/access/auth/operator/login/sdk_login.py).
- [x] T012 [US2] Display fixed, accurate messages in `src/interfaces/portals/licensing_comparison/static/operator_sign_in.js` (delivered: src/interfaces/portals/licensing_comparison/static/operator_sign_in.js).

## Phase 5: User Story 3 - Select the cloud

**Goal**: Align the cloud selector on desktop and mobile screens.

**Independent test**: Browser measurements compare the label and control alignment at both widths.

- [x] T013 [P] [US3] Test form alignment on each shared view in `tests/e2e/web_portal/licensing_comparison/operator_journeys/test_operator_sign_in.py` (delivered: tests/e2e/web_portal/licensing_comparison/operator_journeys/test_operator_sign_in.py).
- [x] T014 [US3] Style the shared form and selector in `src/interfaces/portals/licensing_comparison/static/licensing_comparison.css` (delivered: src/interfaces/portals/licensing_comparison/static/licensing_comparison.css).

## Phase 6: Polish and validation

- [x] T015 Update the sign-in instructions in `documentation/licensing-comparison.md` (delivered: documentation/licensing-comparison.md).
- [x] T016 Add the issue-specific release note in `changelog.d/issue-5280-msp-signin.md` (delivered: changelog.d/issue-5280-msp-signin.md).
- [x] T021 Scope every operator authentication and cleanup cookie to the configured portal port in `identity.py`, `login_policy.py`, `session_store.py`, `login/web.py`, and `operator_routes.py`. Add cross-port regression coverage.
- [x] T022 Release a browser session-retention entry only after successful cleanup in `operator_sessions.py`, `browser_attempts/`, and `operator_routes.py`. Add a failure-and-retry test. (Issue #5302.)
- [x] T023 Keep second-factor cleanup retry outcomes neutral in `login/web.py`. Add a throttle regression test. (Issue #5303.)
- [x] T024 Preserve a live challenge cookie when `login/web.py` returns a separate worker cleanup handle, and verify the browser response in `tests/unit/mist_access_auth_operator/login/test_browser_sign_in_cancellation.py`.
- [x] T025 Preserve session cleanup retry handles for canceled password and code requests in `login/web.py`, and verify both cookie paths in `tests/unit/mist_access_auth_operator/login/test_browser_sign_in_cancellation.py`. (Issue #5305.)
- [x] T026 Set the per-browser cleanup bound from `OPERATOR_SESSIONS_MAX` in `sessions/browser_attempts/retained.py`, and verify full capacity in `tests/unit/mist_access_auth_operator/login/test_browser_delivery_binding.py`. (Issue #5306.)
- [x] T027 Report `worker_unavailable` after a one-shot cleanup retry succeeds in `sessions/operator_sessions.py`, and verify the response in `tests/unit/mist_access_auth_operator/sessions/test_unbound_worker_retention.py`.
- [x] T028 Retry failed pending-challenge releases in `src/mist/access/auth/operator/login/login_policy.py` and cover sweep recovery in `tests/unit/mist_access_auth_operator/login/test_pending_challenge_release.py`. (Issue #5308. Verified without browser activity.)
- [x] T017 Run synthetic authentication, privacy, cleanup, and browser validation described in `design/quickstart.md`. Done: 828 passed, 1 skipped across operator unit, licensing integration, and licensing browser suites. No live Mist call was made.
- [x] T018 Run applicable local gates and review the complete change. Done: 828 passed, 1 skipped. Ruff, Black, mypy, Bandit, compile, STE, and test-quality gates passed.
- [ ] T019 Complete the user-authorized pull request and deployment pipeline after all checks pass. Open: no push, pull request, merge, or deployment has occurred in this pass.
- [ ] T020 Obtain a live MSP sign-in result from the account owner. This task requires the owner's credentials. Left open: only the account owner can perform it, and no live Mist call was made.

## Dependencies and execution order

T002 gates T003 through T012. T004 precedes T005 through T007.
T009 follows T008. T010 precedes T011 and T012.
T013 and T014 can proceed independently from the authentication worker.
T021 precedes T017 because cross-port cookie isolation is part of authentication validation.
T022 through T028 precede T017 and T018 because they close review findings in the authentication lifecycle.
T015 through T019 follow the implementation and relevant tests.
T020 needs an account owner and cannot be performed by an automated test.

## Parallel example

The form layout test and stylesheet can be developed separately from the worker transport test.
Do not edit the same browser test file from two workers at once.

## Implementation strategy

Complete the SDK proof and safe challenge flow first.
Add the failure messages and layout, then validate the shared form on each page.
