"""Run a manual lab address preview in a private, short-lived MSP session."""

from __future__ import annotations

import getpass
import logging
import warnings
from pathlib import Path

from src.foundation.support.utils.input_utils import InputUtils
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview, PreviewError
from src.mist.access.auth.operator.login.clouds import OperatorCloudCatalog
from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService
from src.mist.access.auth.operator.sessions.session_store import OperatorCleanupError, OperatorSessionStore
from src.mist.access.auth.operator.worker.worker_client import WorkerClient

LOGGER = logging.getLogger(__name__)


class CampusConsole:
    """Keep the credential worker and the terminal separate from the shared menu account."""

    @staticmethod
    def service() -> OperatorSessionService:
        """Give this invocation its own store so exit can release all its workers."""

        def worker(identifier: str, _email: str, directory: Path) -> WorkerClient:
            """Use the same isolated process and login deadline as the portal."""
            return WorkerClient(identifier, request_timeout_seconds=60, export_directory=directory)

        return OperatorSessionService(OperatorSessionStore(), worker, Path("data"))

    @staticmethod
    def ask(prompt: str) -> str:
        """Cancel on an empty answer, a disconnected terminal, or an interrupt."""
        LOGGER.info("Requesting a campus preview input.")
        answer = InputUtils.safe_input(prompt, context="campus_preview")
        if not answer:
            raise EOFError
        LOGGER.debug("Received a campus preview input.")
        return answer

    @classmethod
    def sign_in(cls, service: OperatorSessionService) -> str:
        """Accept only a catalog cloud and refuse a terminal that cannot hide secrets."""
        clouds = OperatorCloudCatalog.choices()
        for index, cloud in enumerate(clouds, 1):
            print(f"{index}. {cloud['short']} ({cloud['host']})")
        choice = cls.ask("Mist cloud number: ")
        if choice not in {str(number) for number in range(1, len(clouds) + 1)}:
            raise PreviewError("Select a cloud number from the list.")
        email = cls.ask("Mist MSP email: ")
        LOGGER.info("Requesting private Mist credentials.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Password: ")
            if not password:
                raise EOFError
            code = getpass.getpass("Verification code (press Enter if not required): ")
        LOGGER.debug("Completed the private prompts.")
        print("Checking the MSP account in a separate process.")
        opened = service.open(email, password, code or None, clouds[int(choice) - 1]["host"])
        if not opened.ok or not opened.token:
            raise PreviewError("Mist did not verify MSP access. Check the cloud, account, and verification code.")
        return opened.token

    @staticmethod
    def require_msp(service: OperatorSessionService, token: str) -> None:
        """Check the live store again before showing private addresses."""
        status = service.status(token)
        if status.get("signed_in") is not True or status.get("msp_operator") is not True:
            raise PreviewError("The MSP session is unavailable. Sign in again.")

    @classmethod
    def preview(cls, service: OperatorSessionService) -> None:
        """Use the same input limits, exclusions, and translation rules as the web form."""
        token = cls.sign_in(service)
        cls.require_msp(service, token)
        print("MSP access verified. Use one IP family. Separate entries with commas. An empty answer cancels.")
        sources = cls.ask("Source prefixes (1 to 32): ")
        pool = cls.ask("Lab pool (one prefix): ")
        protected = cls.ask("Protected lab prefixes, including management and transit routes (1 to 128): ")
        hosts = cls.ask("Enter up to 128 hosts, fabric, bgp, templates, or - for none: ")
        routing = ""
        if hosts in ("bgp", "fabric", "templates"):
            print("Use only the campus preview format. Do not enter passwords, keys, or full device exports.")
            print("Include the networks and routing policies for each template. Supply services for application rules.")
            print("For device_pairs under templates, use unique aliases. Match the type, model, and switch role.")
            print("Under templates, use destination_names with a switch or gateway list for each selected type.")
            print("Warning: Another client can use a proposed name after the check. The preview reserves nothing.")
            routing = cls.ask("Enter one JSON line with fabric, templates, gateways and policies, or a combination: ")
            hosts = "-"
        print("Checking the source prefixes and excluding protected routes.")
        preview = LabPreview.build(sources, pool, protected, "" if hosts == "-" else hosts).with_routing(routing)
        cls.require_msp(service, token)
        for kind, pairs in (("Prefix", preview.prefixes), ("Host", preview.hosts)):
            for source, target in pairs:
                print(f"{kind}: {source} -> {target}")
        if preview.routing:
            print("Proposed campus settings. Lab inventory and connectivity are not verified.")
            print(preview.routing)
        print("Check the proposals against the current lab routes. This preview cannot authorize a clone.")


def main() -> int:
    """Own the complete session lifetime, including cancellation and sign-in failure."""
    print("Campus fabric address preview. This tool does not read lab inventory, reserve addresses, or change Mist.")
    try:
        service = CampusConsole.service()
        try:
            CampusConsole.preview(service)
        finally:
            service.close_all()
    except (KeyboardInterrupt, EOFError):
        print("Campus preview canceled.")
        return 1
    except PreviewError as error:
        LOGGER.error("The campus preview stopped before completion.")
        print(str(error))
        return 1
    except (OSError, OperatorCleanupError, getpass.GetPassWarning) as error:
        LOGGER.error("Campus operator session failure: %s", type(error).__name__)
        print("The private session failed. Check the terminal and worker status.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
