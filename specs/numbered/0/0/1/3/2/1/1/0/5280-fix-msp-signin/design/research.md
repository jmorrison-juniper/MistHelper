# Research: Operator Sign-in

## Challenge ownership

**Decision**: Keep one bounded worker and SDK session for both authentication steps.

**Rationale**: The current code destroys the first worker and starts another password login for a code.
The installed SDK replaces its HTTP session during each `login_with_return` call.
The logs do not establish whether this caused the reported live failure.

**Alternative**: Ask for the password again. This cannot preserve the first HTTP session.

## SDK second-factor request

**Decision**: Evaluate `mistapi.api.v1.login.two_factor.twoFactor` with the original session.

**Rationale**: This public method uses the SDK request path and returns an API response.
Synthetic SDK tests must prove cookie continuity and response handling before this decision is accepted.
A synthetic SDK probe preserved cookies and the CSRF header for `twoFactor`.
The method returns response status separately and does not prove that the challenge passed.
The worker must read and verify the identity after the code step.
The SDK authentication flag is true before the code passes and cannot prove success.

**Alternative**: Call the SDK private `_two_factor_authentication` method.
It collapses every non-200 response into the same failure and cannot classify service errors.

## Failure messages

**Decision**: Use only verified response evidence to identify a rejected code.
Treat an unknown response, a timeout, a connection error, or a server failure as a service failure.

**Rationale**: The current SDK helper maps every non-200 code response to one failure string.
The available evidence does not establish the live Mist status for a wrong code.

**Alternative**: Treat every failure as a wrong code. This gives an unsupported diagnosis.

## Browser layout

**Decision**: Use the existing shared sign-in template and style its fields consistently.

**Rationale**: History, comparison, and standalone sign-in use the same component.

**Alternative**: Add separate forms. Separate forms can drift.

## Cookie namespace

**Decision**: Derive every operator authentication and cleanup cookie name from the validated configured portal port.

**Rationale**: Browsers share cookies across ports on one host. Port-specific names prevent one portal from replacing or clearing another portal's cookie.
Only startup configuration selects the port. Request headers do not select the cookie namespace.

**Alternative**: Keep fixed names for session and cleanup cookies. A sign-out on one port could then clear another portal's cookie.
