"""Production entry point for one operator worker process.

The parent process starts this module with ``python -m``. The process reads JSON
requests on stdin and writes JSON replies on stdout. It holds no credentials at start,
and it inherits no ``MIST_*`` variable from the parent.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from mistapi import APISession
from mistapi.__api_response import APIResponse

from src.mist.access.auth.operator.worker.worker import (
    DEFAULT_REQUEST_TIMEOUT_SECONDS,
    run_stdio_worker,
    silence_sdk_output,
    validated_cloud_host,
)

DEFAULT_HOST = "api.mist.com"  # Mist cloud host used when the parent names none


class OperatorApiSession(APISession):  # type: ignore[misc]  # The SDK does not provide type information.
    """Keep the mistapi 0.64 retry path usable for a password session.

    The private hook reports an empty token list as RuntimeError, which the
    SDK retry handler expects. Recheck this contract when the SDK changes.
    """

    def _next_apitoken(self) -> None:
        """Report an empty token list as the condition the SDK retry handler expects."""
        if not self._apitoken:  # Password sessions have no token to rotate after HTTP 429.
            raise RuntimeError("The operator session has no API token to rotate")
        super()._next_apitoken()  # Preserve the SDK rotation behavior when tokens exist.


class PrivateReadSession(OperatorApiSession):
    """Apply the process-wide SDK output policy only inside the dedicated operator process."""

    def mist_get(self, uri: str, query: dict[str, str] | None = None) -> APIResponse:
        """Protect each identity, inventory, and continuation read even if the SDK resets its logger."""
        silence_sdk_output()  # The SDK can log both the request URL and the response body.
        return super().mist_get(uri, query)


def clear_shared_environment() -> int:
    """Remove every MIST_* variable from this process, so the SDK loads no shared token or host.

    Return the number of variables removed. The count is the only fact that the caller logs.
    """
    shared_names = [name for name in os.environ if name.startswith("MIST_")]  # Shared settings only
    for name in shared_names:  # Each shared variable is removed before the SDK reads the environment
        del os.environ[name]  # Remove the shared token, user, password, or host
    return len(shared_names)  # Count only, never the value


def main(argv: Sequence[str] | None = None) -> int:
    """Parse the arguments, build the SDK client, and serve requests until shutdown or end of input."""
    parser = argparse.ArgumentParser(description="Run one operator worker over stdin and stdout.")  # Usage text
    parser.add_argument("--host", default=DEFAULT_HOST, help="Mist cloud host from the SDK catalog")  # Cloud
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_REQUEST_TIMEOUT_SECONDS, help="Seconds allowed for one request"
    )  # Request deadline
    parser.add_argument("--export-dir", default=None, help="Private directory for this session's exports")  # Trusted
    arguments = parser.parse_args(argv)  # Validated arguments
    if validated_cloud_host(arguments.host) is None:  # A host outside the SDK catalog is never used
        parser.error("the host is not a Mist cloud in the SDK catalog")  # Usage error, no host echoed
    protocol_out = sys.stdout  # Replies go to the real stdout, the only channel the parent reads
    sys.stdout = sys.stderr  # Anything printed during setup lands on stderr, never in the replies

    def write_reply(line: str) -> None:
        """Write one reply line and flush it at once."""
        protocol_out.write(line + "\n")  # One reply per line
        protocol_out.flush()  # Deliver it now

    clear_shared_environment()  # Inherited MIST_* settings must not reach the SDK client
    export_directory = Path(arguments.export_dir) if arguments.export_dir else None  # Parent-chosen directory only
    api_session = PrivateReadSession(
        host=arguments.host, show_cli_notif=False, console_log_level=0
    )  # No token is loaded.
    return run_stdio_worker(
        api_session, sys.stdin, write_reply, arguments.timeout, export_directory
    )  # Serve until the worker closes


if __name__ == "__main__":
    sys.exit(main())
