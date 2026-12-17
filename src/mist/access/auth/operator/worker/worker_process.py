"""Production entry point for one operator worker process.

The parent process starts this module with ``python -m``. The process reads JSON
requests on stdin and writes JSON replies on stdout. It holds no credentials at start,
and it inherits no ``MIST_*`` variable from the parent.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from mistapi import APISession

from src.mist.access.auth.operator.worker.worker import DEFAULT_REQUEST_TIMEOUT_SECONDS, run_stdio_worker

DEFAULT_HOST = "api.mist.com"  # Mist cloud host used when the parent names none


def main(argv: Sequence[str] | None = None) -> int:
    """Parse the arguments, build the SDK client, and serve requests until shutdown or end of input."""
    parser = argparse.ArgumentParser(description="Run one operator worker over stdin and stdout.")  # Usage text
    parser.add_argument("--host", default=DEFAULT_HOST, help="Mist cloud host")  # Cloud selection
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_REQUEST_TIMEOUT_SECONDS, help="Seconds allowed for one request"
    )  # Request deadline
    parser.add_argument("--export-dir", default=None, help="Private directory for this session's exports")  # Trusted
    arguments = parser.parse_args(argv)  # Validated arguments
    protocol_out = sys.stdout  # Replies go to the real stdout, the only channel the parent reads
    sys.stdout = sys.stderr  # Anything printed during setup lands on stderr, never in the replies

    def write_reply(line: str) -> None:
        """Write one reply line and flush it at once."""
        protocol_out.write(line + "\n")  # One reply per line
        protocol_out.flush()  # Deliver it now

    export_directory = Path(arguments.export_dir) if arguments.export_dir else None  # Parent-chosen directory only
    api_session = APISession(host=arguments.host, show_cli_notif=False, console_log_level=0)  # No token is loaded
    return run_stdio_worker(
        api_session, sys.stdin, write_reply, arguments.timeout, export_directory
    )  # Serve until the worker closes


if __name__ == "__main__":
    sys.exit(main())
