# Dependency Roll-up Research

## Pylint and Astroid

**Decision**: Include PR #5038 only with a lock and export refresh.

**Rationale**: PR #5038 updates Pylint from 4.1.4 to 4.2.0 in `pyproject.toml` and `requirements-dev.txt`. Pylint 4.2.0 requires Astroid `>=4.4.1,<=4.5`. The current lock and export hold Astroid 4.3.4. Resolve the new dependency through UV, then regenerate the exports.

**Alternatives considered**:

- Apply PR #5038 without a lock refresh. Rejected because the checked-in lock would keep the old Astroid version.
- Add an independent Astroid pin without resolving the lock. Rejected because the lock and exports must match project metadata.
- Exclude Pylint before testing the new version. Keep this option only if the Pylint quality gate exposes unresolved source changes outside this roll-up.

**Evidence**: [PR #5038](https://github.com/jmorrison-juniper/MistHelper/pull/5038), [Pylint 4.2.0 package metadata](https://pypi.org/pypi/pylint/4.2.0/json), `pyproject.toml`, `requirements-dev.txt`, `uv.lock`, and `tests/guardrails/test_dependency_export.py`.

## Reusable Workflow Pin

**Decision**: Include PR #5037 and update its matching guard value.

**Rationale**: PR #5037 changes the full commit for `reusable-auto-merge.yml` in `.github/workflows/auto-merge.yml`. `tests/guardrails/test_auto_merge_issue_close.py` checks the same commit.

**Alternatives considered**:

- Update only the workflow call. Rejected because the existing guard would reject the new commit.
- Use a tag or branch reference. Rejected because the guard requires a full commit.

**Evidence**: [PR #5037](https://github.com/jmorrison-juniper/MistHelper/pull/5037), `.github/workflows/auto-merge.yml`, and `tests/guardrails/test_auto_merge_issue_close.py`.

## Filtered Dependency Updates

**Decision**: Exclude PRs #5035, #4890, and #4888.

**Rationale**: The repository records exact compatibility constraints for these package pairs. Keep the existing dependent package versions until upstream metadata permits the proposed upgrades.

**Alternatives considered**:

- Include every open dependency PR. Rejected because the proposed pins conflict with the current dependency metadata.
- Relax or replace dependent package pins. Rejected because that would expand scope and weaken verified compatibility rules.

**Evidence**:

- [PR #5035](https://github.com/jmorrison-juniper/MistHelper/pull/5035): Kombu 5.7.0 requires packaging 26.3 when Celery's Redis extra is enabled. `mist-ops-platform/pyproject.toml` enables that extra, and `mist-ops-platform/requirements.txt` records packaging 26.3. See [Kombu 5.7.0 metadata](https://pypi.org/pypi/kombu/5.7.0/json).
- [PR #4890](https://github.com/jmorrison-juniper/MistHelper/pull/4890): Celery 5.7.0 requires python-dateutil 2.9.0.post0. See [Celery 5.7.0 metadata](https://pypi.org/pypi/celery/5.7.0/json) and `specs/numbered/0/0/1/2/4/1/1/3/4908-ops-platform-dateutil-pin/design/contracts/ci-dependency-contract.md`.
- [PR #4888](https://github.com/jmorrison-juniper/MistHelper/pull/4888): Radon 6.0.1 requires mando `>=0.6,<0.8`. See [Radon 6.0.1 metadata](https://pypi.org/pypi/radon/6.0.1/json) and `specs/numbered/0/0/1/2/4/0/4/1/4896-mando-radon-pin-conflict/design/contracts/dependency-pin-rule.md`.

## Validation Method

Use the existing lock, export, declaration parity, and workflow guard tests. Run the Pylint quality gate after resolving the new version. Keep source pull requests open until the roll-up branch contains their in-scope changes.
