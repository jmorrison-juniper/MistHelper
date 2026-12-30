### Windows owned process cleanup

- **Fixed**: The session test harness stops its owned Bash process tree on Windows with `taskkill` by exact PID, so a timed-out test no longer leaves a session process running. Issue #5155.
- **Changed**: The restart stall test uses a no-op `sleep` in its synthetic clock, so it finishes inside its 30-second budget on Windows. Issue #5155.
