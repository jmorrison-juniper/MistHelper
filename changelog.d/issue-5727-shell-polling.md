### Shell batch targets stop when a device refuses the shell

- **Fixed**: A shell batch target whose device refuses the connection now ends at once. Its batch no longer keeps reading output for up to 30 seconds, and the connection slot returns to the pool sooner. Issue #5727.
