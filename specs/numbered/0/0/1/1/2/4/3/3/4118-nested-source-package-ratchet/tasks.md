# Tasks: Nested Source Package Ratchet

## Ordered Tasks

- [x] Add the baseline with all 36 current violations. Remediation issue `3824` covers export, and remediation issue `4168` covers the RMA packages. Evidence: `tests/guardrails/nested_package_baseline.json`.
- [x] Add the tracked-path measurement and exact ratchet guard. Evidence: `tests/guardrails/test_nested_package_structure.py`.
- [x] Add failure proofs for new, increased, unknown, missing, malformed, stale, and excess cases. Evidence: `tests/guardrails/test_nested_package_structure.py`.
- Run focused pytest, Ruff, Black, and the test-quality gate. Retired: this was a delivery step, and the change is merged. Proof: PR #4125.
- [x] Update `.github/copilot-instructions.md` after PR #4124 releases or transfers ownership. Evidence: `.github/copilot-instructions.md`.
- Commit the nonconflicting implementation and create a draft pull request. Retired: this was a delivery step, and the change is merged. Proof: PR #4125.

## Acceptance Checks

- [x] The guard reports 170 directories, 36 violations, and 243 total excess. The merged guard test asserted these counts. Proof: PR #4125.
- [x] The guard does not use `__init__.py` to discover directories. Evidence: `tests/guardrails/test_nested_package_structure.py`.
- [x] The active baseline path set matches the measured violation set. Evidence: `tests/guardrails/test_nested_package_structure.py`.
- [x] Every baseline entry has a positive remediation issue number. Evidence: `tests/guardrails/nested_package_baseline.json`.
- [x] The instruction-file blocker is recorded in the pull request. Proof: PR #4125.
