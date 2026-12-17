# Implementation Plan: MSP browser sign-in for the license history portal

**Branch**: `3924-msp-browser-signin` (user-directed; based on `main` `b1e86efe3`) | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md) | **Issue**: #4936

**Input**: Numeric specification `specs/numbered/0/0/1/2/4/2/2/1/4936-msp-browser-signin/spec.md`. Planning phase only. No production code, commit, push, PR, or nested agent in this phase.

Supporting artifacts (under `design/`):

- [design/research.md](design/research.md): evidence, SDK verification, gaps, decisions
- [design/data-model.md](design/data-model.md): exact field constraints, limits, state transitions
- [design/contracts/http-operator-auth.md](design/contracts/http-operator-auth.md): `/operator/login` and `/operator/logout`
- [design/contracts/licensing-routes.md](design/contracts/licensing-routes.md): mode rules and licensing routes
- [design/contracts/ui-states.md](design/contracts/ui-states.md): panel states and error sentences
- [design/contracts/worker-protocol.md](design/contracts/worker-protocol.md): worker allowlist, deadlines, handoff files
- [design/quickstart.md](design/quickstart.md): validation scenarios V-1 to V-35 and live steps V-L1 to V-L7

## Summary

An MSP operator must sign in to the operations portal with a Mist account in the browser, then see only the organizations that account can manage through verified MSP grants. Today every browser shares one server-side Mist session, so `/license-history` lists one direct organization and shows HTTP 403 for the grant list, with no way to change the account.

Implementation decisions:

1. **Reuse #5087** operator authentication through a backend handover. The #5087 backend owner creates a fresh `main`-based branch, cherry-picks the 16 reviewed commits (base `4d1feb32`, branch `jmorrison-juniper-operator-bound-portal-auth`), regroups `operator/` into `identity/`, `login/`, `sessions/`, and `worker/` plus `__init__.py`, and updates imports without aliases. The parent imports that committed range after handover and does not edit the auth package before handover. Do not merge or rebase the old branch, because its base is older than `main` and a merge would delete current licensing files.
2. **One isolated SDK worker per browser session**, with bounded storage, opaque HttpOnly cookies, and a required login throttle. Each session owns a session directory for its export files. The parent calls only the backend's fixed `run_licensing(token, command, payload)` commands (`organizations`, `comparison`, `history_export`) and its safe status read.
3. **Explicit credential mode** in licensing routes. Default `operator`. `shared_environment` is an explicit, labeled server mode. An operator session that is missing, logged out, or expired never falls back to the shared session. The operator path never touches `APISESSION`, `ORG_ID`, or `MistHelper` globals.
4. **Sign-in UI** on the licensing pages and a link on the operations page. Two-factor is a second step that re-asks for the password and the code. No password is kept in browser state.
5. **Scope**: licensing flows only. Legacy menus, the CLI, and the environment-token workflow are unchanged. The wider #4936 hardware-menu and #5087 campus workflow integration are follow-ups (see § Follow-ups). The licensing migration parity is queued after this work and is not expanded here.
6. **Long exports run as a bounded background job.** `POST /api/license-history/export` validates the request and returns HTTP 202 with a job identifier. The page polls `GET /api/license-history/export-jobs/<job_id>`. The `history_export` command has its own deadline of 900 s plus a 30 s grace, measured from worker lock acquisition (DM-L9). Queue time before the lock is not counted, and no absolute job deadline exists. No Gunicorn request is held for the export.

## Technical Context

**Language/Version**: Python 3.15 or newer (constitution). Existing code target.

**Primary Dependencies**: `mistapi==0.64.1` (pinned in `requirements.txt`; the range in `pyproject.toml` is `>=0.64.1,<0.65`), Flask, flask-wtf (CSRF through `SecurityMiddleware`), the existing licensing services under `src/interfaces/portals/licensing_comparison/`, and the #5087 operator package.

**Storage**: In-memory operator session store, process-local, lost on restart. Export files under `DATA_DIR/operator_exports/<random-worker-id>/`. `operator_exports` is the shared constant `EXPORT_DIRECTORY_NAME` in `src/mist/access/auth/operator/sessions/session_store.py`. The `<random-worker-id>` is a random identifier, not the owner digest. `DATA_DIR` default is `data`. Handoff files live in the same directory and are deleted after use.

**Testing**: `pytest` under `tests/unit/licensing_history/operator_auth/`. Flask test client with two cookie jars for two browsers. Synthetic SDK fakes. No live credential. No Mist write.

**Target Platform**: Linux container (`container/scripts/start.sh` runs `gunicorn wsgi:app --workers 1 --worker-class gthread --threads ${PORTAL_THREADS} --timeout 120`) and Windows 11 for local development.

**Project Type**: Web portal feature (Flask blueprint and worker subprocess).

**Performance Goals**: Sign-in in under 2 minutes for an operator (SC-001). Discovery and export have no organization-count cap. Worker deadlines: login 60 s, safe status 30 s, organizations 60 s, comparison 120 s, history export 900 s (background job, DM-L9). Concurrent live sessions: 10, with pending opens counted.

**Constraints**: One Gunicorn worker process (refused otherwise). Read-only Mist calls. Every Mist call through a mistapi method. Secrets never logged. No silent truncation. Operator sessions never fall back to the shared session. Protected transport or loopback only.

**Scale/Scope**: One portal process. Ten operators at a time, at most. Four licensing routes groups plus the sign-in and sign-out routes.

**Known unknowns (not clarification blockers)**:
- Whether the live `self` response carries `session_expiry` for the operator's account. The schema is verified (integer minutes, 10 to 20160, read-only). The live value is unverified without a user login. See research R5 and R6.
- The live `privileges` shape of an MSP account. Tests use the documented schema pinned by the #5087 contract test. Live verification is V-L3, user only.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

Gate status after planning: **PASS with the recorded actions**. Three items are blocking for implementation review and are listed as blockers (B12, B11, and the five-child restructure, B2).

| Gate | Result | Basis and action |
|---|---|---|
| I. Five-item rule | PASS with actions | New code goes only into compliant nested folders (§ Structure). Touched existing non-compliant parents get edits only, no new direct children. Debt recorded in § Complexity Tracking. The #5087 backend owner restructures `operator/` into `identity/`, `login/`, `sessions/`, `worker/`, and `__init__.py` before handover (handover item H2). |
| II. Class-based architecture | AT RISK (blocker B12) | The #5087 modules use module-level functions (`login_operator_session`, `build_self_fetcher`, `identity_from_self_payload`). Action: the backend owner wraps each module's logic in a named class (handover item H3: `OperatorSdkLogin`, `OperatorVerifier`, `IdentityBuilder`). The constitution forbids standalone functions that only delegate. The new code is class-based by design. |
| III. Safety-first | PASS | CSRF on every POST. Input validated before any Mist call (DM-F1). Secrets redacted at the logging boundary (R9, V-23). Destructive categories untouched. No `input()` on the web path (SDK `login()` and `_getself` are not used). |
| IV. Full deployment pipeline | PENDING (implementation) | Local gates, commit, rebase, PR, CI, merge, and deploy are for the parent after implementation. Nothing in this planning phase is committed or pushed. |
| V. Observability and logging | PASS with action | ASCII only. Reason codes, no credential, no Mist text. Action A9: use the same `key=value` log format in every new module, and check the repository logger helper before adding any structured logger. |
| VI. Inline comments | PENDING (implementation) | Required on every new block. Not a planning item. |
| VII. Action logging | PENDING (implementation) | Log before and after each sign-in, discovery, export, download, logout, and expiry (DM-F10). |
| Mist: mistapi only | PASS with action | Every Mist call is an mistapi method (list in § Mist Transport). Action A2: replace the verifier's raw `mist_get("/api/v1/self")` with `mistapi.api.v1.self.self.getSelf`. |
| Mist: owned WebSocket | N/A | No owned WebSocket transport is proposed. |
| Mist: contract tests named | PASS | SDK insufficiency (403): `routes/test_discovery.py`. SDK authentication (mock): `login_and_session/test_sdk_login.py`. Endpoint parity: `isolation/test_export.py` and `worker/test_worker_environment.py` record the parameters of each call. Failure safety: `worker/test_handoff.py` and `isolation/test_export.py`. Redaction: `login_and_session/test_redaction.py`. A missing test fails the gate. |
| Technology: packages | PASS | No new dependency. |
| Technology: file paths | PASS | `pathlib.Path` for data paths. Containment checked (DM-F9). |
| Output backends (`DataExporter.write_with_format_selection`) | AT RISK, pre-existing (blocker B11) | The existing history writers (`export/history/writers.py`) do not use `DataExporter`, and they were unchanged on `main` before this auth change. This slice reuses them unchanged and adds no new writer. This is not a constitutional waiver. Remediation is a separate tracked issue (F3). The private JSON, YAML, and CSV semantics are preserved, and the owner must review the baseline contract. |
| Operational store | PASS | Not used. The session store is in memory and fails closed (restart and expiry end sessions). Export reply only after the file exists and its size is recorded (DM-F8). |
| Data directory | PASS | Export and handoff under `DATA_DIR` (`data/`). |
| Container security | PASS | No change to the container user, `data/` ownership, or base image. |
| Security findings | PASS with action | No `#nosec` without a justification comment. The branch's `# nosec B603` on the worker `Popen` (fixed command list, no shell) is accepted after review. Bandit run at the gate. |
| Documentation | PASS with action | Operator guide, MSP support wiki, licensing comparison page, and README link (A10). |
| Release note | PASS with action | `changelog.d/issue-4936-msp-browser-signin.md` (A11). Process folder exception, see § Complexity Tracking. |
| Escalation | PASS | This spec exists before coding. |
| Branch naming | Deviation recorded (B8) | User-directed `3924-msp-browser-signin` instead of `feat/<issue>-<slug>`. Based on `main`. Not stacked. |

**Spec-folder rule**: `specs/numbered/0/0/1/2/4/2/2/1/4936-msp-browser-signin` is a fixed eight-level base-5 route (0/0/1/2/4/2/2/1). Its parent folder has two children (`4936-msp-browser-signin`, `4936-web-portal-sign-in`), which is compliant. `design/` has four children (`research.md`, `data-model.md`, `quickstart.md`, `contracts/`).

**Post-design re-check**: Passes with the actions above. Blockers remain B1, B2, B11, and B12, and they must clear before implementation review.

## Mist Transport (feature uses Juniper Mist Cloud)

| Call | mistapi method | Use | Mode |
|---|---|---|---|
| Password and second factor | `APISession.login_with_return(email=, password=, two_factor=)` | Sign-in (R5) | Worker |
| Cloud | `APISession.set_cloud(host)` then `get_cloud()` | Before login | Worker |
| Identity | `mistapi.api.v1.self.self.getSelf` | Identity check and grants | Worker |
| MSP organizations | `mistapi.api.v1.msps.orgs.listMspOrgs` | One call per verified MSP grant | Worker |
| License catalog | `mistapi.api.v1.const.license_types.listLicenseTypes` | Once per collection | Worker |
| License summary | `mistapi.api.v1.orgs.licenses.getOrgLicensesSummary` | Per selected organization | Worker |
| License site split | `mistapi.api.v1.orgs.licenses.getOrgLicensesBySite` | Per selected organization | Worker |
| Inventory | `mistapi.api.v1.orgs.inventory.getOrgInventory` (paged) | Per selected organization | Worker |

All calls are read-only except `login_with_return`, which creates a session and changes no configuration. No raw HTTP to a Mist endpoint. The SDK's `login()` and `_getself()` are not used, because they prompt on stdin.

**Contract-test evidence** (executed in implementation, named in § Constitution Check): SDK insufficiency (403 becomes an error), SDK authentication (mock with password and code), endpoint parity (each call receives the same parameters as the existing licensing code), failure safety (one sentence, no partial export), secret redaction (no credential in any record, reply, or file).

## Project Structure

### Documentation (this feature)

```text
specs/numbered/0/0/1/2/4/2/2/1/4936-msp-browser-signin/
  spec.md                      (clarifications added 2026-12-17)
  plan.md                      (this file)
  tasks.md                     (parent creates with speckit.tasks; not in this phase)
  design/
    research.md
    data-model.md
    quickstart.md
    contracts/
      http-operator-auth.md
      licensing-routes.md
      ui-states.md
      worker-protocol.md
```

### Source Code (new and restructured; five children or fewer at each level)

```text
src/mist/access/auth/                          (2 children today -> 3)
  interactive/                                 (existing, untouched)
  __init__.py                                  (existing)
  operator/                                    (NEW from the #5087 backend handover)  5 children
    __init__.py
    identity/                                  3 children
      __init__.py
      verifier.py                              OperatorVerifier (uses getSelf)
      identity.py                              identity and grants (msp_operator advisory only)
    login/                                     4 children
      __init__.py
      sdk_login.py                             OperatorSdkLogin (set_cloud, login_with_return)
      errors.py                                OperatorAuthenticationError
      web.py                                   blueprint: /operator/login, /operator/logout only
    sessions/                                  5 children
      __init__.py
      session_store.py                         bounded store, digests, TTL policy (DM-S1..S5)
      operator_sessions.py                     OperatorSessionService, owner checks, authorization, close hook (H10)
      pending_sign_in.py                       PendingSignInStore (DM-F2, DM-L3..L5)
      login_throttle.py                        FixedWindowLoginThrottle (name and address keys, DM-L1, DM-L2, DM-L6)
    worker/                                    5 children
      __init__.py
      worker.py                                child process loop, allowlist, deadlines, handoff
      worker_client.py                         parent-side client, stderr drained and discarded
      worker_process.py                        entry point (silences SDK first)
      licensing_commands.py                    run_licensing(token, command, payload): organizations, comparison, history_export, safe status

src/interfaces/portals/licensing_comparison/   (8 children today, non-compliant, grandfathered)
  __init__.py                                  EDIT: record_once hook (no web_portal/app.py change)
  routes.py                                    EDIT: mode dispatch on comparison routes
  api.py                                       EDIT: retry wait parameter on ServiceContext (one field)
  export/                                      (3 children -> 4)
    __init__.py, cli.py                        untouched
    history/                                   (existing)
      routes.py                                EDIT: mode dispatch, owner-bound download
    operator_access/                           NEW, 5 children
      __init__.py
      credential_mode.py                       CredentialModeResolver and OperatorSettings: mode, session TTL, worker-count check
      operator_bridge.py                       OperatorLicensingBridge: session lookup, run_licensing adapter, DM-F7 validation, owner-checked download
      operator_routes.py                       GET /license-history/state, GET /api/license-history/organizations
      jobs/                                    NEW, at most 5 children
        __init__.py
        records.py                             ExportJob, ExportTaskResult, JobTimes
        registry.py                            OperatorExportJobs, JobExecution (bounded executor), JobRetention
  static/                                      (3 children -> 4)
    license_history.js                         EDIT: state, sign-in, sign-out
    licensing_comparison.js                    EDIT: state notice
    licensing_comparison.css                   untouched
    operator_sign_in.js                        NEW: form, fetch with X-CSRFToken
  templates/                                   (2 children -> 4)
    license_history.html                       EDIT: sign-in panel and sign-out
    licensing_comparison.html                  EDIT: sign-in link
    operator_account.html                      NEW: shared account panel
    operator_sign_in.html                      NEW: dedicated sign-in page

web_portal/templates/operations.html           EDIT: one link block only (A8, B7)

tests/unit/licensing_history/                  (2 children -> 3)
  test_license_history_service.py              untouched
  test_menu238_mode_cli.py                     untouched
  operator_auth/                               NEW, 5 children
    conftest.py                                synthetic SDK fakes, two-browser helpers, clock
    login_and_session/                         5 children
      test_sdk_login.py
      test_throttles.py
      test_expiry.py
      test_store_bounds.py
      test_redaction.py
    worker/                                    4 children
      test_worker_environment.py
      test_worker_deadlines.py
      test_handoff.py
      test_worker_retry.py
    routes/                                    5 children
      test_state_and_mode.py
      test_sign_in_flow.py
      test_transport.py
      test_discovery.py
      test_export_jobs.py
    isolation/                                 3 children
      test_export.py
      test_two_browsers.py
      test_export_jobs.py

documentation/operator-guide.md                EDIT: "Sign in for a license history export" section
documentation/licensing-comparison.md          EDIT: sign-in, credential mode, export files
documentation/wiki/MSP-Support.md              EDIT: sign-in steps and sentences S1 to S24
documentation/wiki/Web-Portal.md               EDIT: credential mode setting and sign-in
README.md                                      EDIT (optional, one line) (A10)
changelog.d/issue-4936-msp-browser-signin.md   NEW, unique record (process folder exception)
```

**Structure Decision**: New security code sits under `src/mist/access/auth/operator/`, the only compliant branch with room for a five-child package. Licensing-specific glue sits under the existing `export/` folder, which has room for one new child. Tests sit under `tests/unit/licensing_history/`, which has room. No new direct child is added to `tests/unit`, `tests/integration`, `web_portal`, `documentation`, or `licensing_comparison`.

## Touched-file ownership plan

| Path | Action | Owner | Conflict risk |
|---|---|---|---|
| `specs/.../4936-msp-browser-signin/spec.md` | Edited (clarifications, corrected assumptions) | Planning (done) | None |
| `specs/.../4936-msp-browser-signin/plan.md`, `design/**` | Created | Planning (done) | None |
| `specs/.../4936-web-portal-sign-in/**` | Not edited | None | None |
| `src/mist/access/auth/operator/**` | Handover from the #5087 backend owner: ordered commit range, regrouped by the owner | Backend owner (code). Parent imports the range after handover and verifies it. | Low. Parent does not edit before handover. |
| `src/interfaces/portals/licensing_comparison/export/operator_access/jobs/**` | Created | Licensing slice | None |
| `src/interfaces/portals/licensing_comparison/__init__.py` | Edit: record_once hook | Licensing slice | Low |
| `src/interfaces/portals/licensing_comparison/routes.py` | Edit: mode dispatch | Licensing slice | Low |
| `src/interfaces/portals/licensing_comparison/api.py` | Edit: one retry parameter | Licensing slice | Low. Shared CLI behavior unchanged by default value. |
| `src/interfaces/portals/licensing_comparison/export/history/routes.py` | Edit: mode, owner-bound download | Licensing slice | Low |
| `src/interfaces/portals/licensing_comparison/export/operator_access/**` | Created | Licensing slice | None |
| `src/interfaces/portals/licensing_comparison/static/*.js`, `templates/*.html` | Edited, one created each | Licensing slice | Low |
| `web_portal/templates/operations.html` | Edit: one link block | Parent confirms no overlap with #4208 | **Medium** (A8) |
| `tests/unit/licensing_history/operator_auth/**` | Created | Licensing slice | None |
| `tests/unit/mist_access_auth_operator/**` (branch) | Relocated into `operator_auth/`, then removed from the branch import | Parent | Low |
| `documentation/operator-guide.md`, `licensing-comparison.md`, `wiki/MSP-Support.md`, `wiki/Web-Portal.md` | Edited | Docs slice | Low |
| `README.md` | One optional line | Parent decides | Low |
| `changelog.d/issue-4936-msp-browser-signin.md` | Created | Implementation | None |
| **Not touched** | `web_portal/app.py`, `web_portal/templates/base.html`, `web_portal/services/config.py`, `wsgi.py`, `MistHelper.py`, `src/foundation/support/utils/rate_limiting.py`, `container/scripts/start.sh`, `CHANGELOG.md`, `.specify/feature.json`, `requirements.txt`, `pyproject.toml`, and the #5087 branch and worktree | None | (B7 for `app.py`/`base.html` ownership with open PR #4208) |

## Plan of Record (phases for the parent)

**Phase 0 (complete)**: Spec clarified and corrected. Research and design artifacts written. Blockers listed below.

**Phase 1: Backend handover and import (gate).** The #5087 backend owner delivers the operator package. The parent does not edit `src/mist/access/auth/operator/` before handover. Handover items:

- **H1** Manifest: a fresh `main`-based branch, its base SHA, its ordered tip, and the exact commit list.
- **H2** Layout: `operator/` holds `__init__.py` and `identity/`, `login/`, `sessions/`, `worker/`. Each child has at most five items. Imports are updated without aliases.
- **H3** Class-based code: no standalone wrapper functions (`OperatorSdkLogin`, `OperatorVerifier`, `IdentityBuilder`).
- **H4** Tests relocated to `tests/unit/licensing_history/operator_auth/` with the five-child layout.
- **H5** Trusted cloud: `set_cloud(host)` only for DM-C6 values. `get_cloud()` must equal the host.
- **H6** `run_licensing(token, command, payload)` with fixed commands `organizations`, `comparison`, `history_export`, and a safe status read. No other operation and no write.
- **H7** Trusted `data_dir` constructor parameter. Session-owned export directory. Handoff containment checked.
- **H8** Profile lifetime cap (DM-S3). The verified `session_expiry` (integer minutes, 10 to 20160) caps the configured TTL as `min(configured, minutes * 60)` when present and valid. Missing: configured TTL. Present and malformed: sign-in refused. The HTTP cookie uses the effective lifetime. Delivered in `identity/identity.py`, `sessions/operator_sessions.py`, and the tests named in T138 and T139.
- **H9** Separate `history_export` command deadline (900 s plus 30 s grace, DM-L9), measured from worker lock acquisition. There is no absolute job deadline. A 429 gets one bounded retry inside the command deadline (no fixed wall-clock wait is claimed, D22). While a job runs, discovery and comparison return `job_in_progress` (409) at once.
- **H10** Session close hook: cancels export jobs and stops the worker before the session directory is deleted.
- **H11** Worker child environment without `MIST_*` credential variables. SDK console silenced. No prompt-capable SDK method (`login()`, `_getself()`).
- **H12** Zero-grant accounts sign in. Throttles and pending records use DM-L1 to DM-L6 and DM-F2.
- **H13** Blueprint at `login/web.py`, registered only from the licensing record hook. `web_portal/app.py` is not edited.

The handover is recorded in B1 and verified by tasks T010 to T018. The 16 commits below are the scope that the owner regroups. Import these 16 commits from `jmorrison-juniper-operator-bound-portal-auth` in order, after the owner confirms the final list (B1):

1. `0e5656958` feat(auth): add operator-bound portal session module
2. `4f86056e5` docs(specs): record operator auth limitations
3. `3faaad160` test(auth): pin mistapi password and MFA login contract
4. `95cffa187` feat(auth): add operator login wrapper with fixed failure reasons
5. `540e70a9e` test(auth): fail mocked operator login tests closed on network access
6. `4d205b3ad` feat(auth): add long-lived operator worker with allowlisted reads
7. `f24a162cb` feat(auth): bound worker timeouts, serialize commands, and contain SDK console
8. `e7993eaac` fix(auth): silence SDK output in the worker and keep child stderr in memory
9. `3cb351890` fix(auth): route worker through one entry point that silences SDK and blocks tracebacks
10. `1143c21ec` feat(auth): add parent-side worker client with deadlines and cleanup
11. `05daf9be2` feat(auth): bind operator workers to sessions and end them on close or expiry
12. `c3f017b67` fix(auth): match the Mist admin privilege schema for org and MSP grants
13. `980e9e87e` feat(auth): add unregistered read-only operator blueprint
14. `e3be70448` docs(specs): record the operator blueprint and its gaps
15. `a06275380` fix(auth): derive operator cookie lifetime from the store, require throttling
16. `1d53d82ac` fix(auth): bind operator sessions to the process that opened them

The parent recounts with `git rev-list --count 4d1feb32..jmorrison-juniper-operator-bound-portal-auth` to confirm the scope, and compares the count with the handover manifest (H1). The parent imports the owner's committed range with `git cherry-pick <handover-base>..<handover-tip>`. Do not use `git merge` or `git rebase` onto `main`.

The parent verifies the handover and then continues with the parent-side steps below.

The restructure, class wrapping, trusted cloud, login, throttle, worker, and test relocation steps planned earlier as A1 to A7e are now the backend owner's handover items H2 to H13. The parent verifies them through tasks T011 to T018 and does not repeat them. The parent-side steps follow in Phase 2 and Phase 3.

**Phase 2: Licensing integration** (licensing slice):

- **L1** `credential_mode.py`: read `MISTHELPER_LICENSING_CREDENTIAL_MODE`. Invalid value stops startup. Operator mode refuses to start if `WEB_CONCURRENCY` is greater than 1 (R4).
- **L2** `operator_bridge.py`: session lookup from the cookie, the session directory, the owner-checked download.
- **L3** Backend `run_licensing` commands (`organizations`, `comparison`, `history_export`) are called only through `OperatorLicensingBridge`. The parent adds no command code. Operator rules are in `contracts/worker-protocol.md`.
- **L4** `operator_routes.py`: `GET /license-history/state` and `GET /api/license-history/organizations`.
- **L5** Edit `history/routes.py` and `routes.py`: mode dispatch, no `APISESSION` read in operator mode, atomic export, owner-bound download, `no-store` on non-static responses.
- **L6** `record_once` hook in `licensing_comparison/__init__.py`: register the operator blueprint, build the session service from `DATA_DIR`, start the sweeper. No change to `web_portal/app.py`.
- **L7** UI: templates, `operator_sign_in.js`, state-driven panels, sentences S1 to S24 with `textContent`.
- **L8** `api.py`: one retry parameter. Default keeps 60 s for shared mode.
- **L9** `jobs/`: `records.py` (DM-J1 types), `registry.py` (`OperatorExportJobs`, `JobExecution`, `JobRetention`). Job status is served from `operator_routes.py` and the POST export route is in the history route (DM-J1, DM-L7 to DM-L9). `POST` export returns 202. Logout and expiry cancel jobs before the session directory is deleted.

**Phase 3: Documentation and release note** (docs slice):

- **A8** `operations.html`: one link block. Parent checks #4208 first (B7).
- **A9** Logging format: `key=value` reason fields in every new module.
- **A10** Keep the workflow and message reference in the licensing guide. Link the operator guide, MSP wiki, web portal wiki, and README to it.
- **A11** `changelog.d/issue-4936-msp-browser-signin.md`. Name pattern `issue-<number>-<slug>.md`. One change summary for operators.

**Phase 4: Verification** (parent, no PR yet):

- Run `quickstart.md` V-1 to V-35 with the pinned mistapi in a venv.
- Confirm the boundary checks in `quickstart.md` (no edits to `web_portal/app.py`, `base.html`, `wsgi.py`).
- Confirm the five-child counts for every new folder.
- Run `py_compile`, `ruff`, `pylint` on new modules, bandit, and guardrail tests in `tests/guardrails/`.
- Run existing licensing regression tests. Review explicit shared-mode fixtures and the MSP-scope correction separately from behavior changes (SC-008).

**Phase 5: Live verification** (user only): V-L1 to V-L7 in `quickstart.md`. The agent does not enter credentials and does not claim a live MSP profile.

## Limits (fixed defaults)

| Limit | Value | Source |
|---|---|---|
| Operator session TTL | Configured 8 h default (28800 s), bounds 15 min to 12 h. Effective = `min(configured, profile session_expiry * 60)` when the verified profile field is present and valid. Malformed present value refuses sign-in. | Clarification Q3, DM-S3 |
| Failures per login name | 5 per 15 min | DM-L1 |
| Failures per client address | 20 per 15 min | DM-L2 |
| Wrong second-factor codes | 3 per pending sign-in, then refusal for 15 min | DM-L3 |
| Pending sign-in lifetime | 5 min | DM-L4 |
| Live operator sessions | 10, pending opens counted. Eleventh open refused with `worker_limit_exceeded`. No eviction. | DM-S3, DM-S4 |
| Organizations per discovery | No count cap. A discovery error refuses the whole snapshot. | DM-F6 |
| Organizations per export | Complete discovered list, with no separate selection cap | DM-F7 |
| JSON handoff size | 16 MiB. Replies above 64 KiB use a contained JSON handoff. Complete export files have no separate byte cap. | DM-F9, DM-F8 |
| Operator retry after HTTP 429 | One bounded retry inside the command deadline. No fixed wall-clock wait is claimed. A second 429 refuses explicitly (D22). | R2 G8 |
| History export command deadline | 900 s plus 30 s grace from worker lock acquisition. No absolute job deadline. | DM-L9 |
| Running export jobs per session | 1 | DM-L7 |
| Finished export job retention | 900 s | DM-L8 |

## Blockers and open items

| ID | Blocker or open item | Owner | Needed to proceed |
|---|---|---|---|
| B1 | Backend handover from the #5087 owner is not yet received: fresh `main`-based branch, ordered commit range and tip, layout map (H2), `run_licensing` contract (H6), trusted data directory (H7), close hook (H10), deadline parameter (H9), and blueprint path (H13). | #5087 backend owner | Handover manifest recorded in this row. Tasks T010 and T011. |
| B2 | The five-child layout of `operator/` is the owner's regroup (`identity/`, `login/`, `sessions/`, `worker/`, `__init__.py`). | Backend owner; parent verifies | Handover item H2. Task T013. |
| B3 | Imported tests move to `tests/unit/licensing_history/operator_auth/` with the five-child layout. | Backend owner; parent verifies | Handover item H4. Task T013. |
| B4 | The live `session_expiry` value on a real MSP account is unverified. The schema is verified in the local API reference. No user login is available to the agent. | User | V-L3 and V-L7 reported by the user. |
| B5 | Local system Python has no mistapi. | Parent | Venv with `requirements.txt` (quickstart prerequisites). |
| B6 | Gunicorn `--timeout 120` and long exports under gthread are unverified. | Parent and user | V-L6. If it fails, report the measured times and the export deadline (DM-L9) before any change. |
| B7 | `web_portal/app.py` and `web_portal/templates/base.html` are touched by open PR #4208. This plan avoids both. `operations.html` is one link block and needs the parent's overlap check. | Parent | Overlap check, and the base navbar link deferred to a follow-up. |
| B8 | Branch name deviates from the constitution pattern (`feat/<issue>-<slug>`). User-directed. | User | None (recorded). |
| B11 | The constitution requires `DataExporter.write_with_format_selection()` for API exports. The existing history writers do not use it. | Parent | Separate tracked issue for the writer migration. This slice adds no writer. |
| B12 | Standalone functions in the imported modules (constitution II). | Backend owner | Handover item H3. Task T015. |
| B13 | The `setup-plan.ps1` output reported `BRANCH` as `4936-msp-browser-signin`. The checkout is `3924-msp-browser-signin`, and the spec header matches the checkout. `.specify/feature.json` was not changed. | None | Recorded. No action. |

**Resolved in this phase (not blockers)**:
- Reviewer decision in the spec (earlier record): resolved in spec Clarifications. The earlier record is not edited.
- Session expiry source: the local API reference (`documentation/mist-api-openapi31json.json`, `GET /api/v1/self`, schema `admin`) defines `session_expiry` as integer minutes, 10 to 20160, read-only. The pinned SDK does not model it. The configured policy and cap rule are in the spec and DM-S3.
- Rate-limit source: `rate_limiting.py` is a request pacer. The #5087 throttle pattern is used.
- `getOrgInventory` missing from the spec: added to the Mist Transport list.
- Cloud not passed to login: added (handover item H5).

## Reconciliation record (2026-12-17)

This section maps each planned item to its actual evidence. A row marked pending has no passing evidence yet. The checkboxes in `tasks.md` follow this record.

### Delivered state (evidence)

| Area | Actual location | Evidence |
|---|---|---|
| Backend handover (T011) | Owner range imported as a staged tree on `3924-msp-browser-signin` (HEAD still `b1e86efe3`, 32 staged entries, no deleted licensing file in `git status`) | `git diff --cached --name-status`; no new commit exists, and none is required by this record |
| Backend package layout (H2) | `src/mist/access/auth/operator/` with `identity/`, `login/`, `sessions/`, `worker/`, `__init__.py` | Directory listing. Each child holds 5 or fewer items. |
| Backend tests | `tests/unit/mist_access_auth_operator/` (kept in place, see D1) | Owner files exist. Their results are not part of parent evidence. |
| Parent licensing settings | `export/operator_access/credential_mode.py` | Reason codes `invalid_credential_mode`, `invalid_worker_count`, `invalid_session_lifetime`, `multiple_workers_detected` |
| Parent bridge and validation | `export/operator_access/operator_bridge.py` (`OperatorExportRequest`, `OperatorHistoryFiles`, `OperatorLicensingBridge`) | `APISESSION` is not read in this file. The only reads of `APISESSION` in `operator_access` are the shared-mode branch in `operator_routes.py`. |
| Parent routes | `export/operator_access/operator_routes.py` | `OperatorPortalViews.state`, `.organizations`, `.export_job` |
| Export jobs | `export/operator_access/jobs/records.py`, `jobs/registry.py` | `OperatorExportJobs`, `JobExecution`, `JobRetention` |
| Private export directory (#5195) | `EXPORT_DIRECTORY_NAME = "operator_exports"` in `session_store.py`; `DataBrowser` and `OutputFileScanner` exclude it | `routes/test_export_files.py::test_shared_data_browser_refuses_private_operator_exports`, `::test_generic_operation_scan_omits_private_operator_exports`; parent reports 109 related tests passed |
| Organization grants | Discovery in `OperatorLicensingBridge.discover` | `tests/integration/web_portal/licensing_comparison/test_operator_routes.py::TestSignedInRoutes::test_account_discovery_and_selection_are_isolated` |
| Real HTTP and Chromium | `tests/e2e/web_portal/licensing_comparison/operator_journeys/test_real_session.py` (2 cases) | Parent reports both pass: login with CSRF and local cookie, discovery, exclusion before SDK reads, background JSON/YAML/CSV export, logout, missing CSRF returns 400. These use a test account fixture, not a live Mist account. |
| Browser UI | `tests/e2e/web_portal/licensing_comparison/operator_journeys/` (`test_operator_sign_in.py` 7 cases, `test_export_jobs.py` 3 cases) | Parent reports six browser UI tests passed before the real-session cases were added |

### Verified counts (not final)

- 492 passed, 1 skipped in the combined suite before the current updates. This is not a final run.
- Two real HTTP and Chromium cases pass on top of that count. The combined final rerun is pending (T144).
- Known unrelated baseline failures remain open and are not fixed here: #5170 (Windows timing), #5188 (broken wiki link), #5189 (hardcoded `/bin/bash` guard). Do not claim full green.

### Reasoned deviations

| ID | Planned item | Actual | Reason | Safety effect |
|---|---|---|---|---|
| D1 | `tests/unit/licensing_history/operator_auth/` with `login_and_session/`, `worker/`, `isolation/` folders | Only `routes/` exists under `operator_auth/`. Backend tests stay in `tests/unit/mist_access_auth_operator/`. | The owner's backend tests already cover login, sessions, and worker code. Moving them would churn owner files with no gain. Parent route tests use the Flask client and real HTTP cases. | None. No coverage is removed. Planned paths that have no file stay pending. |
| D2 | T013 required `tests/unit/mist_access_auth_operator` to be absent | The directory stays | D1. The deletion requirement is removed. | None |
| D3 | Export directory `data/licensing-history/operator-sessions/<digest>/` | `DATA_DIR/operator_exports/<random-worker-id>/` | The shared constant `EXPORT_DIRECTORY_NAME` already exists and privacy surfaces use it. A random name keeps the owner digest out of paths. | Stronger: no digest in a path |
| D4 | Worker request bound | Test evidence names a 16 MiB shared request bound (`MAX_REQUEST_BYTES`). The earlier 4096-byte line bound is stale. The 2001-ID round trip test exists, and its passing run is not yet confirmed (T141). | The owner changes the transport. Silent truncation is not allowed, so an oversized request must fail visibly (FR-045). | Safe. The fix must not truncate. |
| D5 | Session eviction at the limit | Refusal with `worker_limit_exceeded` | Eviction could close an active operator. The user rule is to refuse the eleventh and never evict. | Stronger |
| D6 | No organization-count cap (earlier 2000 cap removed) | Done. No count cap. | The user requirement. | None |
| D7 | `organization_not_granted` status | 403 in code and in this record | Matches the implemented path and the user rule | None |
| D8 | Constitution export boundary (`DataExporter.write_with_format_selection`) | Existing history writers reused unchanged | Rewriting writers would change CLI behavior (SC-008). Tracked as F3. | Not a safety change |
| D9 | Export job limits not in the spec | Code adds `export_capacity` at 10 active and 100 retained jobs | A bounded executor needs a cap. It limits jobs, not organizations. | Bounded resource use. Record in the canonical doc, not as an org cap. |
| D11 | Busy response for a running export job | Discovery and comparison return `job_in_progress` (409) at once. Login lock timeouts still return `busy` (503). | The 409 is intentional. It tells the operator that an export is running, and it does not wait for the lock. | Safe. No waiting caller can exceed the single-job rule. |
| D12 | Absent or expired token | Both return `session_not_found` (401). | One reason avoids revealing which case applies. | Stronger |
| D13 | Copied live token | Not rejected by browser or IP binding. A bearer token works for its holder until logout, expiry, or revocation. No browser or IP binding is added. | The session cookie is the only credential. Binding would break legitimate use, and the requirement was not verifiable. | The record requires rejection after logout, expiry, and revocation, not a binding that cannot be tested. |
| D14 | Absolute job deadline | None. The enforced limit is the 900 s command deadline plus 30 s grace from lock acquisition. | Queue time before the lock is excluded, so a long wait does not fail a job that has not started. | Bounded by the command deadline and the bounded executor. |
| D15 | Repeated 429 on the grant list | Refused as `grant_list_refused` with no partial list. Not an `upstream_error`. | The grant list is required, so a partial result would hide a missing grant. | Safe. No partial list is shown. |
| D16 | Shared-mode error bodies | Legacy shared API error bodies are kept. No new `shared_environment_unavailable` JSON is invented. | Shared mode is unchanged (SC-008). | None |
| D17 | Shared test fixtures | Fixtures live in the owner `tests/unit/mist_access_auth_operator/conftest.py`, the parent `SyntheticLicensingWorker` and `operator_browsers` fixture in `tests/integration/web_portal/licensing_comparison/test_operator_routes.py`, and the e2e conftest. No new `tests/unit/licensing_history/operator_auth/conftest.py` is created. | Moving or duplicating owner fixtures adds churn with no coverage gain. | None |
| D18 | Standalone functions (constitution II) | Meaningful validation helpers are allowed. The rule forbids only a standalone function that merely delegates to a method. | A validator with its own logic is not a wrapper. | None |
| D19 | Import aliases | Typing aliases and side-effect import aliases are allowed. Compatibility aliases for call sites are still forbidden. | An alias that changes no call site is not a shim. | None |
| D20 | Lost authentication reason | A worker that loses its authentication during a request reports `session_expired`. An absent or expired store token reports `session_not_found` (401). | The two causes differ, and each reason stays accurate. | None |
| D21 | Timeout status | `timeout` returns 504 on the operator command path. The contract is corrected to 504. | 504 is the correct status for an upstream or worker deadline, and the parent code already returns it. | None |
| D22 | Operator 429 retry | No fixed wall-clock wait is claimed. One bounded retry runs inside the command deadline. A second 429 on the grant list refuses discovery as `grant_list_refused`. A second 429 on another read fails the export with no file (`export_incomplete`) or returns `upstream_error` 429. The earlier "10 s" wording is removed. | The 10 s value was not supported by evidence. The requirement is a bounded command and an explicit failure. | No partial list or export is published. |
| D23 | Second sign-in in a browser with a live session | Refused with `already_signed_in` (409, sentence S28). Automatic replacement of the live session is not used, which is an explicit deviation from the generated replacement behavior. A stale, expired, or unknown cookie does not block sign-in. | Replacement would silently end the first account's session, files, and jobs in the same browser. Refusal keeps each account's state under the operator's control (#5208). | Safe. No worker starts for the second account, and the first session keeps working. |
| D24 | Sign-in partial file name | The form lives in `templates/operator_account.html` (included by `license_history.html`). `operator_sign_in.html` is the separate dedicated page. The planned partial name is not used. | The delivered file holds the fields, `role` regions, and cloud select. | None |
| D25 | Close hook name | The planned `cancel_for_session` is replaced by the `closed(owner)` callback that `OperatorPortalSetup.create` passes to `OperatorSessionService`. It cancels the owner's jobs and then removes the folder. | The callback is the delivered mechanism, and its order is covered by the runtime-shutdown test. | Same order as planned: jobs cancelled and worker closed before deletion. |
| D26 | Test group layout | Parent route tests are in `tests/unit/licensing_history/operator_auth/routes/` and `routes/selection/`. Integration tests are in `tests/integration/web_portal/licensing_comparison/access/`. E2E session tests are in `tests/e2e/web_portal/licensing_comparison/operator_journeys/session_end/`. The planned `login_and_session/`, `worker/`, and `isolation/` folders are not used. Owner backend tests stay in `tests/unit/mist_access_auth_operator/`. | Keeps each directory within five children, without moving owner tests. | None |
| D28 | Worker timeout and job outcome | A command timeout returns `timeout` (504) and closes the worker. The worker is bound to its session, so the session closes too. Its export jobs are cancelled (`job_cancelled`), its private files are removed, and a later status poll returns 401 `session_not_found`. The job is not reported as `failed` with `job_deadline_exceeded`. | This is the behavior verified by the real-writer timeout test. Closing the session is the safe response: it removes partial output and keeps secrets out of logs. | Stronger than a failed job that keeps a session open. |
| D27 | Session deadline field | `deadline_at` is removed from DM-J1. The enforced limit is the worker command deadline (900 s plus a 30 s grace, from lock acquisition). | The field had no enforcing code, and the command deadline is the real limit. | None |
| D29 | Failure counters on successful sign-in (#5210) | A successful sign-in clears only the name failure counter. The address quota is unchanged. | Clearing the address counter on each success lets one address reset its own quota. Rate protection stays in force. | Safe. No weakening of address rate protection. |

### Missing requirements (concise)

1. Profile lifetime cap: delivered and in the prior 492-pass run (T138, T139).
2. Request size transport: the 2001-ID case (80156 bytes) fails. Worker agent fix and #5191 shape and pagination are not done (T141).
3. Idle-expiry maintenance: implemented in `sessions/expiry_maintenance.py`, checked as T142 on the recorded 101/65 result.
4. Real `SecurityMiddleware` Chromium tests: 16 passing (previously verified), checked as T143. Logout-clearing cases are included.
4a. Session expiry and logout-token integration coverage: session agent in progress. T074 and T075 stay open until its named tests exist.
4b. Parent `state_and_mode` tests: 14 passing, checked as T100 and T105.
5. Per-case evidence for throttles, redaction, shared-mode label, and two-browser cookie tamper: not yet present in parent tests (T088 to T095, T078, T100, T101, T104, T105).
6. Live MSP sign-in: user-only (T128).
7. The canonical message reference is `documentation/licensing-comparison.md`. It includes `mist_unavailable`, `worker_limit_exceeded`, `cleanup_failed`, and `export_capacity`. It has no obsolete organization-count limit.
8. SC-008 fixture review: the MSP fixtures explicitly select shared mode (`scope: msp`), and CLI behavior is unchanged. Issue #5185 is an intentional, documented MSP-scope fix, not a hidden regression.
9. Verified acceptance: 33 integrated and browser cases pass, including real two-tab sign-out and private comparison CSV output. Issue #5214 preserves optional defaults. Issue #5216 has a demonstrated red/green lifecycle-log regression. The later session and access suites report 110 passed. Fatal-timeout coverage separately checks publication cancellation, private-file removal, and secret-safe logs.
8. Final combined rerun, changelog guardrail, STE, and gates (T117, T120 to T127, T144).

## Follow-ups (recorded, not in this change)

- **F1** Operations navbar link in `base.html`, after PR #4208 lands.
- **F2** Wider #4936 hardware-menu and #5087 campus workflow integration. Legacy menus still use shared `MistHelper` globals and are not per-user authenticated. This change does not imply they are.
- **F3** Review and reconcile the existing private history writers with the export constitution (B11, #5217). Preserve private JSON, YAML, and CSV output. This baseline conflict remains unresolved.
- **F4** Remediation of five-child debt in `licensing_comparison` (8), `web_portal` (7), `tests/unit` (51), `tests/integration` (26), `documentation` (73). Tracked as a separate issue, not in this change.
- **F5** Licensing migration parity, queued after this authentication work. Not expanded here.
- **F6** Multi-worker deployment: a shared session store, or a refusal to start (the spec assumes one worker).

## Complexity Tracking

> Fill ONLY if Constitution Check has violations that must be justified

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| `licensing_comparison/` has 8 children (non-compliant, grandfathered). Touched: edits only, plus one new child `export/operator_access/` placed under `export/` (3 to 4). | The licensing routes live there. | A new direct child of `licensing_comparison/` is forbidden. Placing glue under `export/` keeps every new folder compliant. |
| `web_portal/` has 7 children (non-compliant). Touched: `templates/operations.html` edit only. | The operations UI link must be on that page. | Editing `app.py` or `base.html` conflicts with PR #4208. |
| `tests/unit/` has 51 children (non-compliant). New tests placed in `tests/unit/licensing_history/operator_auth/`. | Existing licensing tests live there. | A new direct child of `tests/unit/` is forbidden. |
| `tests/integration/` has 26 children (non-compliant). Not used. Two-browser tests are in unit tests. | Flask test client is enough. | Adding an integration folder breaks the rule. |
| `documentation/` has 73 children (non-compliant). Only existing files are edited. | Operator guide and wiki already exist. | New document folders break the rule. |
| `changelog.d/` has 339 children. The fragment is a required unique record (process folder exception). | Repository workflow requires one fragment per change. | None. Record debt and track remediation separately (F4). |
| Constitution II: the imported #5087 modules use standalone functions. | Module-level helpers from the branch. | Fixed by backend handover item H3 before review. Recorded as blocker B12 until then. |
| Constitution export boundary: existing history writers do not use `DataExporter`. | Pre-existing code path reused unchanged. | Rewriting the writers would change the existing CLI behavior (SC-008). Tracked in F3. |

## Completion Report

- **Branch**: `3924-msp-browser-signin` (based on `main` `b1e86efe3`). No commit, push, PR, or nested agent was made in this phase.
- **Plan**: `specs/numbered/0/0/1/2/4/2/2/1/4936-msp-browser-signin/plan.md`
- **Design artifacts**: `design/research.md`, `design/data-model.md`, `design/quickstart.md`, `design/contracts/http-operator-auth.md`, `design/contracts/licensing-routes.md`, `design/contracts/ui-states.md`, `design/contracts/worker-protocol.md`
- **Spec updated**: `spec.md` (Clarifications section, corrected session-expiry, rate-limit, and transport assumptions, and the reviewer placeholder resolved). The earlier record `4936-web-portal-sign-in` is not edited.
- **Not changed**: `.specify/feature.json`, `web_portal/app.py`, `web_portal/templates/base.html`, `wsgi.py`, and the #5087 branch and worktree.
- **Next**: The #5087 backend handover (B1 to B3) gates the parent import. The task list is in `tasks.md`.
