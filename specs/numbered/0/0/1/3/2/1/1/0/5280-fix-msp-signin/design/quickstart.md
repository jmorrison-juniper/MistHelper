# Validation Guide

Use the isolated worktree and its Python 3.15 virtual environment.
Run the operator login, session, and worker unit tests.
Run the synthetic SDK contract and integration tests.
Run the licensing sign-in browser tests at desktop and mobile widths.
Verify that all tests pass and that the browser tests make no live Mist requests.

The tests must exercise the transitions in [data-model.md](data-model.md) and the [sign-in contract](contracts/sign-in.md).
The pending-release test must prove that a later expiry sweep retries cleanup without browser activity.
An account owner must verify a live MSP sign-in separately.
Do not perform a live configuration-write test.

## Required local checks

Run the operator unit tests and licensing integration tests:

```powershell
python -m pytest tests/unit/mist_access_auth_operator/login tests/unit/mist_access_auth_operator/sessions tests/unit/mist_access_auth_operator/worker tests/integration/web_portal/licensing_comparison/access -q
```

Run the licensing sign-in browser journeys at desktop and mobile widths:

```powershell
python -m pytest tests/e2e/web_portal/licensing_comparison/operator_journeys -q
```

The cross-port test checks identity, session, pending-challenge, and cleanup cookie names.
The account owner must verify one live MSP sign-in after the local checks pass.
