# Tasks: Wired clients in the client pick list

- [x] T001 Reproduce the empty client list in the sweep (menu 75), and read the AttributeError.
- [x] T002 Confirm the real module in the installed SDK.
- [x] T003 Correct the call, and correct the three stand-ins.
- [x] T004 Add the SDK drift guard with a floor and a known-drift list.
- [x] T005 Prove the guard red twice: the wrong module, and a stale exemption.
- [x] T006 Run the local gates and the portal suite.
- T007 Deploy to the 8055 server, and confirm a client list with wired clients in a browser.
  Retired: PR #3237 records the deploy and a browser sample, but it does not name the client
  list. A guard now resolves each SDK call of the portal.
  Proof: `tests/unit/web_portal/test_portal_sdk_calls.py`.
