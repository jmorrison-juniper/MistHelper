### Address audit cache connection cleanup

- **Fixed**: The address audit cache closes its SQLite connection after each read and each write. A cache hit still returns the committed row, and a failed write still rolls back. Issue #5698.
