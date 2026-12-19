# Sign-in Contract

The browser sends the password in the first HTTPS or loopback form submission.
The browser sends a code only after the server reports `mfa_required`.
The code submission must address the browser-bound pending challenge.
No password, code, cookie, or upstream response body may appear in a URL or rendered error.

The server returns a verified session only after both Mist authentication and identity verification succeed.
A confirmed code refusal is distinct from an unknown service or transport error.
Expired or invalid browser bindings do not submit a code to Mist.
Identity, session, pending-challenge, and cleanup cookies use names derived from the validated configured portal port.
Request headers do not select the cookie namespace, so portals on one host do not overwrite or delete each other's cookies.

The initial form hides the code field.
The challenge form exposes one code field and does not request the password again.
The cloud selector and labels align with the other controls on desktop and mobile screens.
