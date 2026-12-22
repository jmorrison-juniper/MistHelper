# Contract: Start-Script DNS Block (Handoff To Issue #5473)

**Status**: Blocked. Do not edit `container/scripts/start.sh` until the parent sends the file handoff from the coordinated #5473 session.

**Spec**: [../../spec.md](../../spec.md) | **Result lines**: [dns-result-line.md](dns-result-line.md)

## Location

Replace lines 92 to 117 of `container/scripts/start.sh`. Those lines hold the current comment block and the current DNS code. The new block starts with the marker `# DNS_PREFLIGHT_BEGIN` and ends with the marker `# DNS_PREFLIGHT_END`. The tests find the block by these markers.

## Block

```sh
# DNS_PREFLIGHT_BEGIN
# Repair container name resolution before any service starts. The preflight runs with the interpreter that the image provides.
DNS_PREFLIGHT_PYTHON="/usr/local/bin/python3"  # The image interpreter. The image has no python3.13.
DNS_PREFLIGHT_ERRORS="$(mktemp 2>/dev/null)" || DNS_PREFLIGHT_ERRORS="/dev/null"  # Hold the error output. Fall back to /dev/null, so the start continues.
DNS_PREFLIGHT_STATUS=0  # Hold the exit status. Zero means the interpreter finished.
log_container_event "[DNS] Detail: running the name resolution preflight with $DNS_PREFLIGHT_PYTHON."  # Log before the action, so the log shows each attempt.
DNS_PREFLIGHT_REPORT="$(cd /app && "$DNS_PREFLIGHT_PYTHON" -m src.foundation.runtime.bootstrap.dns_preflight 2>"$DNS_PREFLIGHT_ERRORS")" || DNS_PREFLIGHT_STATUS=$?  # The || keeps set -e from stopping the start. The status keeps the cause.
if [ -s "$DNS_PREFLIGHT_ERRORS" ]; then  # Log each detail line, because a warning explains a failed repair.
    while IFS= read -r DNS_PREFLIGHT_DETAIL || [ -n "$DNS_PREFLIGHT_DETAIL" ]; do  # Read each line, including a last line without a newline.
        log_container_event "[DNS] Detail: $DNS_PREFLIGHT_DETAIL"  # One detail line in the container log.
    done < "$DNS_PREFLIGHT_ERRORS"
fi
if [ "$DNS_PREFLIGHT_STATUS" -eq 0 ] && [ -n "$DNS_PREFLIGHT_REPORT" ]; then  # The preflight finished and printed its result line.
    log_container_event "$DNS_PREFLIGHT_REPORT"  # The one result line.
else
    DNS_PREFLIGHT_LAST_ERROR="$(grep -v '^[[:space:]]*$' "$DNS_PREFLIGHT_ERRORS" 2>/dev/null | tail -n 1 || true)"  # The last non-empty error line names the cause, because a traceback ends with the exception.
    log_container_event "[DNS] WARNING: the name resolution preflight did not finish. Exit status $DNS_PREFLIGHT_STATUS. Last error line: ${DNS_PREFLIGHT_LAST_ERROR:-no error text was written}."  # Explain the failure in one line.
fi
if [ "$DNS_PREFLIGHT_ERRORS" != "/dev/null" ]; then  # Never remove /dev/null, because other commands depend on it.
    rm -f "$DNS_PREFLIGHT_ERRORS"  # Remove the temporary error file.
fi
# DNS_PREFLIGHT_END
```

## Rules

1. The interpreter is `/usr/local/bin/python3`. The block names no other interpreter path.
2. Stderr goes to a temporary file. If `mktemp` fails, stderr goes to `/dev/null`. The `mktemp` line and the `grep` line discard only their own error text. The block never removes `/dev/null`.
3. Every command in the block is guarded, so `set -e` cannot stop the start (FR-007).
4. The before-action detail line is logged before the preflight runs. The result line or the failure line is logged after it runs.
5. Each stderr line is logged as a detail line, including a last line without a newline.
6. The block removes only its own temporary file.
7. The comment above the block names no host resolver mount, because the shipped compose file does not provide one (FR-015).
8. The log text is ASCII only.

Caution: removing the `|| DNS_PREFLIGHT_STATUS=$?` guard stops the start script when the preflight fails.

Warning: never remove `/dev/null`. Removing it breaks commands in the container.

## Acceptance

The subprocess tests in the preflight test file run this block under `bash`. They use a stub interpreter and a temporary directory for four cases:
- The stub prints one result line. The block logs one result line and exits with 0.
- The interpreter path does not exist. The block logs one `process_failed` line with exit status 127 and the last error line, and it exits with 0.
- The stub writes a warning to stderr, with no trailing newline on the last line. The block logs one detail line for each stderr line, and no detail line counts as a result line.
- The stub prints nothing and exits with 0. The block logs one `process_failed` line, and it exits with 0.
