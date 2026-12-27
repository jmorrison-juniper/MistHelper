# Browser Identity Contract

This contract records the decision for the browser identity cookie and the unbound handle cookie.
It applies to `POST /operator/identity` and to the sign-out route. It is the compatibility record for issue #5312.

## Decision

The server never writes a posted value into a cookie.
The server writes the identity cookie only with a value that it issues. It uses `BrowserIdentity.new_token()`.
The server issues a value only when the browser sends no identity cookie.
The server does not write the unbound handle cookie again while the browser already holds that handle.

## Reason

A value from the request must not reach `Set-Cookie`. The shape check on the posted identity did not satisfy
CodeQL `py/cookie-injection`, and the alerts stayed open on the previous head. A server-issued value removes the
data flow from the request to the cookie. The browser also keeps the handle it already holds, so the server has
no reason to send that handle again.

## Protocol

`POST /operator/identity` keeps the form field `identity`, the CSRF check, and the `no-store` header.
The reply depends on the identity cookie that the browser sends.

| Cookie held by the browser | Posted identity | Status | Reason | Set-Cookie | JSON `identity` |
| - | - | - | - | - | - |
| None | Valid | 200 | `identity_ready` | Issued value | Same issued value |
| Equal to the posted value | Valid | 200 | `identity_ready` | None | Absent |
| Different from the posted value | Valid | 409 | `browser_identity_conflict` | None | Absent |
| Any | Missing or invalid | 400 | `invalid_input` | None | Absent |

The page stores an issued value in its shared IndexedDB record before it enables sign-in.
The page runs each handshake under the Web Locks API when the browser provides it.
Tabs of one origin then issue at most one identity after the cookie is lost.

## Compatibility

- Normal browsers: the cookie already matches the shared record, so the reply is 200 and no cookie is written.
  The cookie keeps its attributes and stays a session cookie with no Max-Age.
- Browsers without a cookie: the server issues a new identity. The page replaces the shared record with it.
- Multiple tabs: tabs of one origin read the same record. A tab that loads after the issue reads the issued value.
- Multiple ports: the cookie name and the IndexedDB database both include the configured port. No port reads or writes
  another port's values.
- Conflicts: a different cookie still returns 409, and the cookie does not change. The page keeps sign-in disabled and
  shows the existing sentence.
- Unbound handle: the browser keeps the handle while the release stays open. The cookie is cleared when the release
  finishes. Retry behavior does not change.

## Constraints

- The identity changes when the browser loses its identity cookie. A sign-in step that depends on the old identity
  must start again. This happens only when the browser clears cookies during a sign-in.
- A browser that holds an earlier shared identity in storage, and no cookie, receives a new identity. The page then
  replaces the stored value with the issued value.
- A page loaded before the upgrade keeps its old script. That script does not store an issued value, so the stored
  value and the cookie can differ. Sign-in works on that page, but the next load of the new script shows the conflict
  sentence. Reloading does not clear this state. The identity cookie is a session cookie. The browser removes it when
  the browser session ends, unless it restores session cookies. Clearing the site data also restores sign-in.
- When the page cannot write the issued value to IndexedDB, sign-in stays disabled. The next load can show the conflict
  sentence. Clearing the site data restores sign-in.
- Without the Web Locks API, two tabs can each receive an issued value. This happens when both tabs start a handshake at
  the same moment after the cookie is lost. The cookie that arrives last wins. The next load can show the conflict sentence.

## Verification

- Unit tests: `tests/unit/mist_access_auth_operator/login/test_identity_handshake.py`,
  `test_browser_sign_in_cancellation.py`, and `test_identity_cross_origin_race.py`.
- Browser tests: `tests/e2e/web_portal/licensing_comparison/operator_journeys/test_identity_two_tabs.py`.
- CodeQL: the two `py/cookie-injection` alerts must close on the next publication. Do not dismiss them.
