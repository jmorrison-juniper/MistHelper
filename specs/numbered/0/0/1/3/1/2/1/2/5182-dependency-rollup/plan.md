# Implementation Plan: Dependency Roll-up

**Branch**: `5182-dependency-rollup` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

**Input**: Numeric specification at `specs/numbered/0/0/1/3/1/2/1/2/5182-dependency-rollup/spec.md`.

## Summary

Combine the Pylint 4.2.0 update with its required Astroid release, and combine the reusable workflow pin update with its guardrail. Regenerate the lock file and exported requirements. Exclude packaging 26.4, python-dateutil 4.0.0, and mando 0.8.2 because their dependent packages require incompatible versions.

## Technical Context

**Language/Version**: Python 3.15 or newer for project checks.

**Primary Dependencies**: Pylint 4.2.0, its required Astroid version, and `uv` for lock and export validation.

**Storage**: None.

**Testing**: Focused pytest guardrails for dependency declarations, lock and export parity, and the reusable workflow pin.

**Target Platform**: Windows, macOS, Linux, and GitHub Actions.

**Project Type**: Python CLI with GitHub Actions maintenance workflows.

**Performance Goals**: None. This change updates development tools and CI configuration only.

**Constraints**: Keep `pyproject.toml`, `uv.lock`, and `requirements-dev.txt` consistent. Preserve the full commit pin and its guardrail. Do not change runtime dependencies or Mist Cloud behavior.

**Scale/Scope**: Two compatible pull request updates. Three conflicting package updates remain excluded.

## Constitution Check

- **Five-item rule**: Use the managed eight-level base-5 route for this specification. Keep five children or fewer at every new level. The feature root will contain `spec.md`, `plan.md`, `tasks.md`, and `design/`.
- **Repository structure**: Change only dependency declarations, generated lock exports, the workflow pin, and its existing guardrail. Do not add a source package or a direct child under `specs/`.
- **Class-based architecture**: No runtime classes or functions change.
- **Safety**: No Mist Cloud operation, production device, user data, or secret changes.
- **Quality gates**: Run locked dependency, export parity, declaration parity, workflow guardrail, and Pylint checks. Do not suppress a failure.
- **Merge policy**: Preserve source pull request changes before closing any overlapping pull request. Use automatic merge only after the branch is current and all required checks pass. Use manual merge if repository policy blocks automatic merge.
- **Release note**: No user-visible product behavior changes. Do not add a release-note fragment.

**Constitution Check Result**: Pass. The scope changes development dependency metadata and CI wiring only.

## Project Structure

### Documentation

```text
specs/numbered/0/0/1/3/1/2/1/2/5182-dependency-rollup/
  spec.md
  plan.md
  tasks.md
  design/
    research.md
    data-model.md
    quickstart.md
    checklists/
      requirements.md
```

### Source Code

```text
pyproject.toml
requirements-dev.txt
uv.lock
.github/workflows/auto-merge.yml
tests/guardrails/test_auto_merge_issue_close.py
```

**Structure Decision**: Keep the change in existing project and CI files. Generate `uv.lock` and `requirements-dev.txt` from `pyproject.toml` with the established UV commands. Update the existing workflow guard with the new full commit.

## Phase 0: Research

Resolve the version constraints and the workflow guard behavior before implementation. Record evidence and alternatives in `design/research.md`.

## Phase 1: Design

Record each candidate's source, constraint, decision, and evidence in `design/data-model.md`. This is a review aid, not a runtime schema. The change adds no external interface, so no contract files are needed.

Use `design/quickstart.md` for the lock, export, and focused test commands.

## Validation Plan

1. Run `uv lock --check` after updating the dependency lock.
2. Run the dependency lock, export, declaration parity, and workflow guardrail tests.
3. Run the Pylint quality gate against `src/`.
4. Confirm that the source pull request changes are present in the roll-up branch before replacing any overlapping pull request.
5. Rebase the roll-up branch on current `main` and wait for every required check before enabling automatic merge, if allowed.
