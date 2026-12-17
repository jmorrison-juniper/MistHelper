# Implementation Plan: Licensing comparison parity

**Branch**: `5234-licensing-comparison-parity` | **Date**: 2026-12-17 | **Spec**: [Specification](spec.md)

**Input**: The managed issue #5233 specification in this directory.

## Summary

Restore the source comparison calculations and report workflow without replacing the isolated account system.
Use the visible browser table as the single report submitted to the validating CSV exporter.
Use one purchase pool and subtract aggregate entitlement.
Complete MSP pagination and reject malformed access evidence for #5235.

## Technical Context

**Language/Version**: Python 3.15.2 and existing browser JavaScript.

**Primary Dependencies**: Flask, mistapi 0.64.1, the shared exporter, and existing Playwright tooling.

**Storage**: Browser session storage and owner-private CSV files. No database changes.

**Testing**: Source Node fixtures, pytest integration tests, Chromium journeys, and the repository quality gates.

**Target Platform**: Windows development and the existing Linux Podman application container.

**Project Type**: Existing Flask portal feature.

**Performance Goals**: Calculate changed purchases from the current snapshot without additional organization reads.

**Constraints**: No live cloud writes, organization cap, shared-account fallback, new port, or new dependency.

**Scale/Scope**: One comparison workflow and its complete MSP discovery boundary.

## Constitution Check

The design passes the safety and transport checks. Final implementation evidence remains required.

- Use the existing application and shared exporter. Keep generated output within the selected account directory.
- Keep report validation within the existing `export` group without increasing the noncompliant portal package.
- Keep each new module and class within five declared behavior groups.
- Keep each new method within 25 lines and cyclomatic complexity ten.
- Preserve existing account workers, CSRF, private paths, and synthetic test boundaries.
- Use named SDK operations and the supported `get_next` helper. Add negative continuation tests.
- Preserve source attribution and write the target independently.
- Use one unique changelog fragment. Do not edit the shared changelog or feature selector.
- Record existing long methods in `service.py` and the browser script as existing debt.
- Reduce touched method length where practical. Do not expand an unrelated refactor.
- Use a Conventional Commit, protected pull request, exact-revision deployment, and post-merge health evidence.
- Defer optional commit hooks until coherent feature files pass their applicable local checks.

Existing process-folder debt remains outside this repair.
The incremental action keeps every new specification level bounded and retains the established hierarchy guards.

## Project Structure

### Documentation (this feature)

```text
specs/numbered/0/0/1/3/1/4/1/3/5233-licensing-comparison-parity/
  spec.md
  plan.md
  tasks.md
  analysis.md
  design/
    research.md
    data-model.md
    quickstart.md
    contracts/
    checklists/
```

### Source Code (repository root)

```text
src/interfaces/portals/licensing_comparison/
  api.py
  comparison.py
  service.py
  export/
    __init__.py
  static/
    licensing_comparison.js
    licensing_comparison.css
  templates/
    licensing_comparison.html
    operator_account.html
tests/integration/web_portal/licensing_comparison/
tests/e2e/web_portal/licensing_comparison/
```

**Structure Decision**: Edit existing feature modules without adding a direct production package child.
Reuse existing integration and browser test modules.
Do not edit campus worker authorization or WAN runtime files.
Issue #5240 permits only the reviewed unused-import removal entry and its negative test in the existing public-symbol guard.
Preserve every existing registry entry and unrelated test.

## Complexity Tracking

| Existing debt | Required boundary | Incremental action |
| --- | --- | --- |
| Existing portal package exceeds five children. | Do not add a direct child. | Keep validation within `export/`. |
| Existing browser methods exceed the method limit. | Avoid another browser framework. | Replace duplicated rendering with normalized report rows. |
| Existing service methods exceed 25 lines. | Preserve tested authorization behavior. | Extract touched validation and response logic where necessary. |
