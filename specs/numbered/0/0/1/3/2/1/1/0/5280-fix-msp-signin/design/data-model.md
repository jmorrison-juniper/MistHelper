# Authentication Data Model

## Pending challenge

A pending challenge belongs to one browser and one isolated worker.
It has a finite expiry and uses an existing capacity slot.
It holds no browser-visible password or code.
The server validates the browser binding and attempt limit before a code submission.
Failed releases stay in the bounded cleanup table. The expiry sweep retries them without browser activity.

## State transitions

`signed_out` becomes `pending` only when Mist requests a second factor.
`pending` becomes `verified` only after Mist accepts the code and the worker verifies the identity.
Expiry, cancellation, terminal failures, and completed verification release or transfer worker ownership.
No other browser can adopt the pending worker.

## Verified operator session

A verified operator session holds the verified identity and isolated worker.
The existing session lifetime, resource limits, and sign-out cleanup remain in effect.

## Cookie namespace

The browser stores identity, session, pending-challenge, and cleanup cookies under names that include the configured portal port.
The server reads and deletes only cookie names for its own configured port.
The request host and forwarded headers never select the cookie namespace.
