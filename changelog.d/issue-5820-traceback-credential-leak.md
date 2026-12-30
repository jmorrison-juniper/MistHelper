### Keep credentials out of console and file tracebacks

- **Security**: A traceback no longer prints the values of local variables. Before this change, a failed name lookup could print the Mist API token in `podman logs` and in the service log files under `data/`. Examine old logs, and replace the token if a log holds it. Issue #5820.
- **Fixed**: The redaction rule for credential values now applies to exception messages on the console and in `data/script.log`. The log file also keeps the complete traceback. Issue #5820.
