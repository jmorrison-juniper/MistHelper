### Shell batch targets need proof of every command

- **Fixed**: If the device closes the shell before the command list finishes, the target records `failed`. It does not record `completed`. The `reason_code` value is `completion_unproven`. Issue #5730.
