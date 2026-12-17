# Feature Specification: MSP browser sign-in for the license history portal

**Feature Branch**: `3924-msp-browser-signin`

**Created**: 2026-12-17

**Status**: Draft

**Issue**: GitHub #4936, "i see an error, and also no way to login as a MSP user" on the live `/license-history` page

**Record**: `specs/numbered/0/0/1/2/4/2/2/1/4936-msp-browser-signin`

**Input**: User description: "i see an error, and also no way to login as a MSP user" on the live /license-history page. The operations portal on port 8055 has no browser sign-in. Every browser uses one shared Mist session. Organization discovery returns HTTP 403 and shows one direct organization. The page has no account switch.

**Relationship to earlier records**: The record `4936-web-portal-sign-in` describes a browser sign-in that sets one process session for every browser. This record covers the MSP licensing history scope. It requires one isolated session for each browser. **Resolved (see Clarifications, 2026-12-17):** for licensing routes, this record supersedes the process-session model of `4936-web-portal-sign-in`. The earlier record is not edited.

## Clarifications

### Session 2026-12-17

- Q: Does this record replace the process-session model of `4936-web-portal-sign-in`? A: For the licensing routes, yes. Each browser holds its own operator session. The shared environment session stays available only through the explicit mode in FR-036. The earlier record is not edited.
- Q: How does the second-factor step work without a stored password? A: The server stores a pending sign-in record that holds the login-name digest, the cloud, the wrong-code count, and the expiry. It never stores the password. When Mist asks for a code, the form asks for the password and the current code again. A wrong code keeps the pending record open until the attempt limit in FR-019 is reached.
- Q: Where does the session lifetime come from? A: The configured policy is default 8 hours, minimum 15 minutes, maximum 12 hours. The live `GET /api/v1/self` admin schema in the local API reference defines `session_expiry` as an integer in minutes, from 10 to 20160, read-only. When the field is absent, the configured lifetime applies. When it is present and valid, the effective lifetime is the smaller of the configured lifetime and `session_expiry * 60` seconds, and the cookie uses that lifetime. When it is present and malformed, the sign-in is refused. Live confirmation on a real account remains a user-only check (V-L3, V-L7).
- Q: What does a refused grant list show? A: Any refused `listMspOrgs` call shows the refused-list error and no organization list. Direct organizations come only from verified `privileges` entries of the signed-in account. The portal does not read the `ORG_ID` environment value in operator mode.
- Q: Can an export keep partial results? A: No. If any selected organization fails to read, the export writes no file and shows one error sentence.
- Q: Which limiter applies? A: The #5087 `FixedWindowLoginThrottle` pattern, plus a per-client-address limit. The existing `rate_limiting.py` module is a request pacer and is not reused for sign-in limits.
- Q: How is the shared environment mode selected? A: By the environment setting `MISTHELPER_LICENSING_CREDENTIAL_MODE`. The value `operator` is the default. The value `shared_environment` names the shared session, and an invalid value stops startup.
- Q: Who supplies the operator authentication package? A: The #5087 backend owner delivers a fresh `main`-based branch. It holds the 16 reviewed commits, regrouped into `identity/`, `login/`, `sessions/`, `worker/`, and `__init__.py`. The parent imports that committed range after handover and does not edit the auth package before handover.
- Q: How do long exports run? A: POST starts a bounded background job and returns HTTP 202 with a job identifier. The page polls a status route. The history export command has a 900 s deadline plus a 30 s grace, measured from worker lock acquisition. Queue time before the lock is not counted, and no absolute job deadline exists. Logout cancels the session's jobs and stops its worker before it deletes only that session's private export files. No shared historical file is deleted.
- Q: Are the lifecycle and resource defaults still subject to confirmation? A: No. They are fixed in the plan: the configured 8-hour default and the profile cap rule, one running job per session, 900 s finished-job retention, and the history export command deadline of 900 s plus a 30 s grace from lock acquisition. These are conservative defaults that need no user confirmation step.

## Terms

Each term has one meaning in this record.

- **Operations portal**: The Flask application on port 8055. The entry point is `wsgi.py`.
- **Shared session**: The one Mist API session that `wsgi.py` creates from environment values or `.env` at startup. The portal stores it as `APISESSION`.
- **Environment token workflow**: The existing CLI and server path that reads Mist credentials from environment values or `.env`.
- **Account sign-in**: The browser form that takes the work email, the password, the cloud, and an optional second-factor code.
- **Operator session**: The signed session that one successful account sign-in creates. It belongs to one browser only.
- **Pending sign-in**: A half-finished account sign-in that waits for a second-factor code.
- **MSP grant**: A verified Mist privilege that gives the account access to one or more managed organizations.
- **Organization list**: The organizations that the portal discovers from verified MSP grants for one operator session.
- **Export file**: A license history file that the portal writes for one operator session.
- **Export job**: One background license history export for one operator session. It ends as `complete`, `failed`, or `cancelled`.
- **Protected transport**: An HTTPS connection, or an HTTP connection to a loopback address.

## Safety notes

- Warning: A log record, a response, or a file that holds a password, a second-factor code, or a Mist token gives every reader that credential. Redact these values at the logging boundary.
- Warning: A session that another browser can read exposes the Mist credentials, the organization list, and the export files of the first browser.
- Warning: A silent fallback to the shared session makes the portal read Mist data with a different account. The operator does not know the account changed.
- Caution: A 403 response shown as an empty organization list hides a missing grant. The operator then assumes that no organizations exist.
- Caution: The live sign-in needs the operator to type the operator's own credentials in the browser. Operators must never type credentials into chat. Agents must never request, store, or use the credentials of a person.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Sign in with a Mist account in the browser (Priority: P1)

An MSP operator opens the license history page in a browser. The page shows a sign-in form when no operator session exists for that browser. The operator enters the work email, the password, and the cloud. When the account needs a second factor, the portal shows a second-factor step. After a valid sign-in, the operator sees the license history page for that account.

**Why this priority**: Without a browser sign-in, an MSP operator cannot use the page with the operator's own MSP grants. This is the reported gap.

**Independent Test**: Start the portal with no environment credentials and no `.env` credentials. Use a fake Mist client that accepts one account with one second-factor code. Sign in through the browser form. The license history page then shows the organizations that the fake grants allow.

**Acceptance Scenarios**:

1. **Given** the portal starts with no environment credentials, **When** a browser opens `/license-history`, **Then** the page shows the sign-in form and does not call Mist.
2. **Given** an account that needs a second factor, **When** the operator submits the correct password, **Then** the portal shows the second-factor step and does not create an operator session yet.
3. **Given** a pending sign-in, **When** the operator submits the correct second-factor code, **Then** the portal creates an operator session for that browser only and opens the license history page.
4. **Given** an account that does not need a second factor, **When** the operator submits the correct password, **Then** the portal creates the operator session without the second-factor step.
5. **Given** an operator session, **When** the browser loads the license history page, **Then** the page names the signed-in account and shows the organizations for that account.

### User Story 2 - See every organization that the account is granted (Priority: P1)

After sign-in, the operator sees each organization that the account can manage through verified MSP grants. The operator selects one or more organizations and exports the license history, as the existing workflow does.

**Why this priority**: The reported page shows only one direct organization. The operator needs the full list from the MSP grants to use the page.

**Independent Test**: Use a fake account with grants to three organizations. Sign in. The page lists three organizations. Select two and export. The export contains data for the two selected organizations only.

**Acceptance Scenarios**:

1. **Given** an account with MSP grants to three organizations, **When** the operator signs in, **Then** the page lists all three organizations.
2. **Given** a Mist response that refuses the organization list, **When** the operator opens the page, **Then** the page shows one error sentence that names the refused list. The page does not show an empty list as a success.
3. **Given** an account with no MSP grants, **When** the operator opens the page, **Then** the page shows one sentence that says no managed organizations are granted. This state is not an error.
4. **Given** an organization list, **When** the operator selects organizations and starts an export, **Then** the portal runs the existing read-only collection and writes the export for that operator session.
5. **Given** a request that names an organization outside the discovered list, **When** the portal receives the request, **Then** the portal refuses the request and does not call Mist for that organization.

### User Story 3 - Keep each browser isolated (Priority: P1)

Two browsers can use the portal at the same time. Each browser has its own Mist credentials, organization list, and export files. A browser can download only the export files that it created. Logout or session expiry ends the operator session. The portal then shows the sign-in form. The portal does not use the shared session again for that browser.

**Why this priority**: A shared session exposes one operator's account and data to another operator. This risk blocks the fix.

**Independent Test**: Open two browser sessions with two fake accounts. Sign in to both. Check that each browser sees only its own organizations. Export from each browser. Check that each download link works only in its own browser. Log out one browser. Check that the other browser still works.

**Acceptance Scenarios**:

1. **Given** two browsers with two signed-in accounts, **When** each browser loads the organization list, **Then** each browser sees only the organizations of its own account.
2. **Given** an export from one browser, **When** the other browser requests the download link, **Then** the portal refuses the request.
3. **Given** a signed-in browser, **When** the operator logs out, **Then** the portal ends that operator session and shows the sign-in form.
4. **Given** a logged-out browser, **When** the browser requests a license history route, **Then** the portal refuses the request and does not use the shared session.
5. **Given** an operator session past its lifetime, **When** the browser sends a request, **Then** the portal ends the session and shows the sign-in form.
6. **Given** a shared environment session, **When** an operator session expires, **Then** the portal does not fall back to the shared session.

### User Story 4 - Limit repeated wrong codes and guesses (Priority: P2)

A wrong password or a wrong second-factor code gives one plain sentence. The sentence tells the operator the next action. Repeated wrong attempts for one account or one client address are slowed or refused for a set time.

**Why this priority**: A sign-in form without limits allows password and code guessing. The portal must block brute force before the operator can rely on the form.

**Independent Test**: Submit wrong codes in a loop from one client address. The portal refuses further attempts for the set time and shows one sentence. A later attempt after that time succeeds with the correct code.

**Acceptance Scenarios**:

1. **Given** a refused password, **When** the operator submits the form, **Then** the page shows one sentence that says the password or the email is wrong. The page does not say which field is wrong.
2. **Given** a wrong second-factor code, **When** the operator submits it, **Then** the page keeps the pending sign-in open and shows one sentence that says the code is wrong.
3. **Given** a set number of wrong codes for one pending sign-in, **When** the operator submits another code, **Then** the portal ends the pending sign-in and refuses further attempts for that account for a set time.
4. **Given** repeated failed sign-ins from one client address, **When** the limit is reached, **Then** the portal refuses sign-in attempts from that address for a set time and logs the refusal without the credentials.
5. **Given** a sign-in attempt, **When** the portal writes a log record, **Then** the record holds no password, no second-factor code, and no Mist token.

### User Story 5 - Keep the environment token workflow explicit (Priority: P2)

The CLI and the server environment token workflow keep working. The portal uses the shared session only when the operator starts the portal with an explicit setting that names the shared session. The portal does not use the shared session because a browser sign-in failed.

**Why this priority**: The CLI and the existing server deployments depend on this path. A silent switch to the shared session would hide the account that the portal uses.

**Independent Test**: Start the portal with the explicit shared-session setting and no browser sign-in. The license history page works with the shared session and shows that the shared session is active. Start the portal without the setting. The page shows the sign-in form.

**Acceptance Scenarios**:

1. **Given** the explicit shared-session setting is off, **When** a browser opens the page without an operator session, **Then** the page shows the sign-in form and does not use the shared session.
2. **Given** the explicit shared-session setting is on, **When** a browser opens the page, **Then** the page names the shared session as the data source.
3. **Given** the CLI environment token workflow, **When** an operator runs the CLI, **Then** the CLI behaves as before this change.

### User Story 6 - Document the sign-in for operators (Priority: P3)

The operator guide and the project wiki explain how to sign in, how to select organizations, how sessions end, and what each error sentence means. The documents state that the operator types the operator's own credentials in the browser.

**Why this priority**: Operators need the steps to use the new sign-in. Support depends on these documents.

**Independent Test**: Read the operator guide section and the wiki page. Each error sentence on the page appears in the documents with its cause and its next action.

**Acceptance Scenarios**:

1. **Given** the operator guide, **When** an operator reads the sign-in section, **Then** the section explains the browser steps and the second-factor step.
2. **Given** the wiki page, **When** an operator reads the error section, **Then** each error sentence has a cause and a next action.
3. **Given** the documents, **When** a reader looks for credential handling, **Then** the documents state that operators enter credentials only in the browser.

### Edge Cases

- What happens when the account has MSP grants to zero organizations? The page shows the "no managed organizations" sentence. It does not show an error.
- What happens when Mist refuses the organization list with HTTP 403? The page shows the refused-list error. It does not show an empty list as success.
- What happens when Mist returns HTTP 429 during sign-in or discovery? The operator path makes one bounded retry inside the command deadline. If the grant list is still rate limited, the portal refuses discovery with the refused-list sentence and shows no partial list. A second 429 on another read fails the export with no file.
- What happens when the server restarts? All operator sessions end. Each operator must sign in again.
- What happens when the portal runs more than one worker process? The portal refuses to start with a session store that the workers do not share. The record assumes one worker process.
- What happens when a session cookie is missing, altered, unknown, or belongs to a logged-out, expired, or revoked session? The portal treats the browser as signed out. A copied live token is a bearer credential. Its holder can use it until logout, expiry, or revocation. The portal adds no browser or IP binding.
- What happens when the sign-in form arrives without a valid CSRF token? The portal refuses the form and shows one sentence that says the form expired. It does not create a session.
- What happens when the operator opens two tabs in one browser? Both tabs use the same operator session. Logout in one tab ends the session for both tabs.
- What happens when an export is running and the session expires? The export stops for that session. The portal writes no download link for that session.
- What happens when the requested cloud is not accepted by Mist? The portal shows the cloud refusal sentence and keeps no pending sign-in.
- What happens when a browser connects without protected transport and not from a loopback address? The portal refuses the sign-in form. It shows one sentence that says sign-in needs HTTPS.
- What happens when two accounts export the same organization at the same time? Each export file belongs to the session that created it. The file names do not collide.

## Requirements *(mandatory)*

### Functional Requirements

**Sign-in**

- **FR-001**: The portal MUST show a browser sign-in form for `/license-history` when no operator session exists for the browser.
- **FR-002**: The sign-in form MUST take the work email, the password, the cloud, and a second-factor code when the account needs one.
- **FR-003**: The portal MUST call the Mist sign-in method with the submitted credentials and a second-factor code when one is given.
- **FR-004**: The portal MUST create an operator session only after Mist accepts the credentials and any required second factor.
- **FR-005**: The portal MUST show a second-factor step when Mist asks for a second factor, and MUST keep the pending sign-in open for that browser only.
- **FR-006**: The portal MUST NOT create an operator session from a pending sign-in in another browser.
- **FR-007**: The sign-in form MUST refuse submission without a valid CSRF token.
- **FR-008**: The sign-in form MUST use the existing address and access controls of the portal.

**Operator sessions**

- **FR-009**: Each operator session MUST belong to one browser and MUST hold its own Mist session object.
- **FR-010**: Each operator session MUST end after its effective lifetime. The configured lifetime is default 8 hours, minimum 15 minutes, and maximum 12 hours. A valid profile `session_expiry` (integer minutes, 10 to 20160) caps it at `min(configured, minutes * 60)`. A malformed present value refuses the sign-in. The HTTP cookie uses the effective lifetime.
- **FR-011**: The portal MUST end an operator session on logout, on expiry, and on a server restart.
- **FR-012**: When an operator session ends, the portal MUST NOT fall back to the shared session for that browser.
- **FR-013**: The portal MUST store operator sessions in bounded storage. At ten live sessions, including pending opens, the portal MUST refuse a new open with `worker_limit_exceeded`. It MUST NOT evict or close an active operator session.
- **FR-014**: The session cookie MUST hold only an opaque identifier. The cookie MUST NOT hold a password, a second-factor code, a Mist token, or an organization list.
- **FR-015**: The portal MUST treat a missing, altered, or unknown session cookie as signed out.

**Limits and failures**

- **FR-016**: The portal MUST show one plain sentence for each failure. Each sentence MUST name the next action.
- **FR-017**: A refused password MUST show a sentence that does not name the field that is wrong.
- **FR-018**: A wrong second-factor code MUST keep the pending sign-in open until the set number of attempts is reached.
- **FR-019**: After the set number of wrong codes, the portal MUST end the pending sign-in and MUST refuse further attempts for that account for a set time.
- **FR-020**: The portal MUST limit sign-in attempts per client address for a set time after repeated failures.
- **FR-021**: The portal MUST NOT expose the sign-in form on a connection that is not protected transport, unless the connection comes from a loopback address.
- **FR-022**: The portal MUST log each sign-in outcome, each refusal, and each expiry. A log record MUST NOT hold a password, a second-factor code, a Mist token, or a session identifier.

**Organization discovery**

- **FR-023**: The portal MUST discover organizations only from verified MSP grants of the signed-in account.
- **FR-024**: The portal MUST NOT invent an organization scope or a grant.
- **FR-025**: When Mist refuses the organization list, the portal MUST show an error sentence. The portal MUST NOT show an empty list as success.
- **FR-026**: When the account has no MSP grants, the portal MUST show a "no managed organizations" sentence. The portal MUST NOT show this state as an error.
- **FR-027**: The portal MUST show each discovered organization with its name and its identifier.
- **FR-028**: The portal MUST refuse a selected organization that is not in the discovered list for that operator session.

**Collection and export**

- **FR-029**: The license history collection MUST use only read-only Mist calls.
- **FR-030**: The portal MUST NOT write any configuration to Mist from the license history feature.
- **FR-031**: The collection MUST use the Mist session of the operator session that started it. The collection MUST NOT use the shared session for that request.
- **FR-032**: Each export file MUST belong to the operator session that created it. The portal MUST store export files in a directory that the session owns.
- **FR-033**: The download route MUST refuse a file that another operator session owns. The refusal MUST NOT reveal that the file exists.
- **FR-034**: The portal MUST name export files so that two sessions cannot overwrite the same file.
- **FR-035**: An export that the session ends before completion MUST NOT produce a download link.

**Shared environment workflow**

- **FR-036**: The portal MUST use the shared session only when the operator starts the portal with an explicit setting that enables the shared session.
- **FR-037**: When the shared session is in use, the page MUST name the shared session as the data source.
- **FR-038**: The CLI and the server environment token workflow MUST keep their current behavior.

**Documentation**

- **FR-039**: The operator guide MUST explain the licensing browser workflow and link to the canonical message reference for each reason and next action.
- **FR-040**: The project wiki MUST distinguish licensing browser sessions from legacy launcher sessions and link to the same canonical workflow and message reference.
- **FR-041**: The documents MUST state that operators type their own credentials only in the browser, and never in chat.
- **FR-042**: The changelog fragment MUST describe the change for operators.
- **FR-043**: An export request MUST validate its input, start a bounded background job, and return HTTP 202 with the job identifier. The job belongs to the operator session. A status request for another session's job MUST show no existence hint. A job that is cancelled, fails, or passes its deadline MUST NOT produce a download link.
- **FR-044** (privacy, #5195): Private operator export files under `operator_exports/` MUST NOT appear in any generic data browser listing, preview, or resolution, and MUST NOT appear in the generic output file scan. Each of these surfaces MUST exclude that directory through the one shared constant, so a future surface cannot expose it by accident.
- **FR-045** (request size, #5196): An export selection of up to the complete discovered list MUST reach the worker without truncation. A request that does not fit the current worker transport bound MUST fail with a clear reason, never a partial selection. The 2001-ID case (80156 bytes) is the regression case.
- **FR-046** (repeated sign-in, #5208): A sign-in request with a live browser session MUST return `already_signed_in` (409). It MUST preserve that session and start no worker. An absent, expired, or unknown session cookie MUST NOT prevent sign-in.

### Mist Cloud Transport Requirements *(include if feature uses Mist Cloud)*

The feature uses these mistapi methods. Each method is read-only except the sign-in method, which creates a session and does not change configuration.

- **Sign-in**: The mistapi API session login method that accepts a second-factor code. Verified in mistapi 0.64.1, the version pinned in `requirements.txt`: `APISession.login_with_return(email=, password=, two_factor=)`. The cloud is set before the call with `set_cloud(host)`. The method `login()` is not used, because it calls `_getself`, which prompts on stdin. The planning phase MUST NOT use direct HTTP to a Mist REST endpoint when a working mistapi method exists.
- **Self identity check**: `mistapi.api.v1.self.self.getSelf` replaces the raw `mist_get("/api/v1/self")` call of the #5087 verifier. `getSelf` does not prompt, and it is the mistapi method for this endpoint.
- **Profile and grants**: `mistapi.api.v1.self.self.getSelf`, read to obtain verified privileges and MSP grants.
- **Organization list**: `mistapi.api.v1.msps.orgs.listMspOrgs`, read for each verified MSP grant.
- **License catalog**: `mistapi.api.v1.const.license_types.listLicenseTypes`, read once for each collection.
- **License summary and site split**: `mistapi.api.v1.orgs.licenses.getOrgLicensesSummary` and `mistapi.api.v1.orgs.licenses.getOrgLicensesBySite`, read for each selected organization.
- **Inventory pages**: `mistapi.api.v1.orgs.inventory.getOrgInventory`, read with paging for each selected organization, as the existing collector does.
- **WebSocket transport**: Not required by this feature.

Contract-test evidence MUST cover:

- SDK insufficiency: the existing `listMspOrgs` call returns HTTP 403 for the reported account. The test MUST show that the portal reports this state as an error.
- SDK authentication: the sign-in method accepts a password and a second-factor code. The test MUST use a mock. No test MUST use a production credential.
- SDK endpoint parity: each call uses the method above and receives the same parameters as the existing licensing code.
- Failure safety: each Mist failure leads to one error sentence and no partial export.
- Secret redaction: no log record, response, or file holds a password, a second-factor code, or a Mist token.

### Key Entities *(include if feature involves data)*

- **Account sign-in attempt**: One submitted form. It holds the email, the cloud, the attempt time, and the result. It does not hold the password or the code after the attempt ends.
- **Pending sign-in**: One half-finished sign-in for one browser. It waits for a second-factor code. It has a set attempt limit and an expiry time.
- **Operator session**: One signed session for one browser. It holds the Mist session object, the account identifier, the discovered organization list, the expiry time, and the owned export directory.
- **MSP grant**: One verified grant from the account to one managed organization. It holds the organization identifier and the organization name.
- **Export file record**: One file that one operator session created. It holds the owning session, the file name, the format, and the creation time.
- **Export job**: One background export for one operator session. It holds the job identifier, the owning session, the status, the requested organizations and formats, the deadline, and the files when complete.
- **Failure record**: One log record for one refusal or failure. It holds the outcome, the time in UTC ISO 8601, and the client address. It holds no credential.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An operator with a valid MSP account signs in from the browser and sees the license history page in under 2 minutes, without any environment credential on the server.
- **SC-002**: The organization list shows 100% of the organizations that the verified MSP grants of the account allow, in the fake-account test set.
- **SC-003**: In a test with two browsers and two accounts, 0 organizations, 0 export files, and 0 download links cross from one browser to the other.
- **SC-004**: After logout or expiry, 100% of the requests in the test set show the sign-in form. 0 requests use the shared session.
- **SC-005**: A refused organization list shows an error in 100% of the test cases. 0 test cases show an empty list as success.
- **SC-006**: After the set number of wrong second-factor codes, 100% of the further attempts for that account are refused for the set time.
- **SC-007**: 0 log records, responses, or files in the test set hold a password, a second-factor code, or a Mist token.
- **SC-008**: The CLI and environment token workflow pass their existing tests with no change in result.
- **SC-009**: The operator guide and MSP wiki MUST link to the canonical licensing guide. Its message reference MUST explain each refusal reason and next action.

## Assumptions

- The portal runs as one worker process. This matches the current container command with one worker and several threads. A deployment with more worker processes must use a shared session store or must refuse to start.
- Operator sessions are process-local. A server restart ends them, and each operator signs in again.
- The session lifetime uses the bounded policy in the Clarifications. The live admin schema defines `session_expiry` in minutes (10 to 20160, read-only). The portal applies it as a cap when it is present and valid, and refuses the sign-in when it is malformed. The live field value is not yet confirmed on a real account.
- The shared session stays available only through the explicit setting in FR-036. The default is off for the license history page.
- The sign-in form uses the existing CSRF, address, and access controls of the portal. The record does not add a new access control system.
- The limits for wrong codes and attempts per address use the #5087 fixed-window throttle pattern, with a per-address limit added. The exact numbers are recorded in `plan.md` and `design/data-model.md`. The existing `rate_limiting.py` module is a request pacer and does not apply.
- Mist grants are the only source of organization scope. The portal does not infer scope from a direct organization or from a cached list.
- The sign-in step for an account without a second factor uses the same form. The second-factor field stays empty.
- Live testing needs an operator to type that operator's own credentials in the browser. The record does not assume that any agent holds these credentials. The unauthenticated portal state from the live page is the verified problem. No live sign-in attempt is part of this specification phase.
- The upgrade capture portal already has sign-in and second-factor pages. This feature reuses the shared authentication behavior and does not copy the whole upgrade capture application.
- The operator authentication package on branch `jmorrison-juniper-operator-bound-portal-auth` (issue #5087) is implementation context. Its isolated SDK workers, verified grants, and bounded session storage reach this record through the #5087 backend owner's handover, which is a fresh `main`-based branch with the regrouped layout. The parent does not edit the package before handover. This record does not depend on the old branch being merged.
- Login throttling and process-local routing safeguards from #5087 are required by this record and must be complete before the feature ships.
- Export files stay in the existing data directory. Each session owns a random-named subdirectory under `DATA_DIR/operator_exports/`, and that directory is private (FR-044).
- The feature is read-only for Mist. No configuration write is in scope.
- Documentation changes go to the operator guide and the project wiki. No other user-facing document is in scope.
