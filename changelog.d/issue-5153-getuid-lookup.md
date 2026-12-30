### Resolve the UID lookup without a None default

- **Fixed**: Container detection resolves the UID account lookup without a `None` default, which clears the Pylint E1102 not-callable finding. Missing, non-callable, and unknown lookups still return not containerized. Issue #5153.
