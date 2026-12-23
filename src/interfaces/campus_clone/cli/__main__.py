"""Preview settings or review new templates and an optional new site in a private MSP session."""

from __future__ import annotations

import argparse
import getpass
import logging
import warnings
from pathlib import Path

from src.foundation.support.utils.input_utils import InputUtils
from src.interfaces.campus_clone.cli.requests.component_selection import ComponentSelectionCli
from src.interfaces.campus_clone.cli.requests.device_selection import DeviceSelectionCli
from src.interfaces.campus_clone.cli.requests.directory import Choices, PreviewDirectory
from src.interfaces.campus_clone.cli.requests.review import (
    BuildDisplay,
    ProfileDisplay,
    ProfilePlan,
    SelectedPlan,
    SwitchDisplay,
)
from src.interfaces.campus_clone.cli.requests.switch import SwitchFlow
from src.interfaces.campus_clone.cli.validation import ChoiceValidator, SelectionValidationError
from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import (
    CampusScope,
    DeviceChoices,
    DeviceSurvey,
)
from src.interfaces.campus_clone.domain.device_selection import DeviceRequest, DeviceSelector
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import FabricPool, LabPreview, PreviewError
from src.mist.access.auth.operator.login.clouds import OperatorCloudCatalog
from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService
from src.mist.access.auth.operator.sessions.session_store import OperatorCleanupError, OperatorSessionStore
from src.mist.access.auth.operator.worker.campus.staging.schema import Allocation, SwitchRequest, SwitchScope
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
            if opened.reason == "timeout":  # A late worker reply does not prove that the credentials failed.
                raise PreviewError("The MSP login timed out. Start a new login. No clone action started.")
            raise PreviewError("Mist did not verify MSP access. Check the cloud, account, and verification code.")
        return opened.token

    @classmethod
    def choose(cls, label: str, choices: Choices, directory: PreviewDirectory) -> str:
        """Bind the entered number to the exact list that the operator saw."""
        directory.require_access()
        for number, item in enumerate(choices, 1):
            print(f"{number}. {ascii(item.name)} ({item.scope_id})")
        answer = cls.ask(f"{label} number: ")
        try:
            return choices[ChoiceValidator().menu_index(answer, len(choices))].scope_id
        except SelectionValidationError:
            LOGGER.error("The operator did not select a listed item.")
        raise PreviewError("Select a number from the list.")

    @classmethod
    def select(cls, directory: PreviewDirectory) -> tuple[str, ...]:
        """Select two different organizations and one site from each."""
        print("Reading the MSP directory. Site labels do not verify connectivity or authorize a change.")
        choices = directory.page(()).organizations
        source = cls.choose("Source organization", choices, directory)
        target = cls.choose("Destination organization", choices, directory)
        print("Checking organization access and reading both site lists.")
        sites = directory.page((source, target)).sites
        first = cls.choose("Source site", sites[0], directory)
        second = cls.choose("Destination site", sites[1], directory)
        return source, target, first, second

    @classmethod
    def preview(cls, service: OperatorSessionService, *, dry_run: bool = False) -> None:
        """Use the same input limits, exclusions, and translation rules as the web form."""
        directory = PreviewDirectory(service, cls.sign_in(service))
        directory.require_access()
        print("MSP access verified. Supply one pool and protected routes per IP family. Separate entries with commas.")
        print("An empty answer cancels.")
        print("Enter sites for preview labels. Enter switch or gateway to review one unattached lab template.")
        print("Enter pair to review both unattached templates with the same name and address map.")
        print("Enter new-site to create both templates and a separate site. Enter site-result to check the site.")
        print("Use devices and 1,5,6,8 for two unattached gateway profiles. Use profile-result for each name.")
        print("Use devices and 1,2,5 for one to five switch profiles with additional static interfaces only.")
        print("Use 1,2,5,6,8 for those switches and two gateways with one address map. Switches come first.")
        print("Use 1,2,3,4,5,6,8 and site-profiles to include both new templates and a new site.")
        print("For these site actions, select the existing lab site to protect. It will not change.")
        print("Enter result for a switch result or gateway-result for a gateway result.")
        print("Enter devices to compare source and lab device counts by type and model without changes.")
        print("Enter map to pair source and lab devices and translate reported EVPN links without changes.")
        print("Enter build to review EVPN generation without storage. Enter build-result to check a prior request.")
        sources = cls.ask(
            "Source prefixes (1-32), sites, devices, map, build, switch, gateway, pair, new-site, or result command: "
        )
        if sources in (
            "devices",
            "map",
            "build",
            "build-result",
            "switch",
            "gateway",
            "pair",
            "new-site",
            "result",
            "gateway-result",
            "site-result",
            "profile-result",
        ):
            SwitchConsole.run(directory, sources, dry_run=dry_run)
            return
        selection = cls.select(directory) if sources == "sites" else ()
        if selection:
            sources = cls.ask("Source prefixes (1 to 32): ")
        preview = cls.calculate(sources)
        if selection:
            print("Checking the selected organizations and sites again.")
            for label in directory.page(selection).labels:
                print(label.encode("ascii", "backslashreplace").decode("ascii"))
        directory.require_access()
        for kind, pairs in (("Prefix", preview.prefixes), ("Host", preview.hosts)):
            for source, target in pairs:
                print(f"{kind}: {source} -> {target}")
        if preview.routing:
            print("Proposed campus settings. Lab inventory and connectivity are not verified.")
            print(preview.routing)
            print("Reference design comparison only. The proposal stays unchanged.")
            for note in preview.advisories:
                print(note)
        print("Check the proposals against the current lab routes. This preview cannot authorize a clone.")

    @classmethod
    def calculate(cls, sources: str) -> LabPreview:
        """Translate only the operator inputs, never the settings of a selected site."""
        pool = cls.ask("Lab pool (one prefix per IP family): ")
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
        return LabPreview.build(sources, pool, protected, "" if hosts == "-" else hosts).with_routing(routing)


class InventoryConsole:
    """Use the existing terminal selectors and the same report as the portal."""

    @staticmethod
    def ask(prompt: str) -> str:
        """Cancel if the terminal closes while the operator selects devices."""
        return CampusConsole.ask(prompt)

    @staticmethod
    def show(text: str) -> None:
        """Keep device and component prompts on the private terminal."""
        print(text)

    @staticmethod
    def _pool(components: tuple[str, ...]) -> FabricPool | None:
        """A comparison needs no pool unless the operator requests address translation."""
        if not {"fabric_topology", "networks"}.issubset(components):
            return None
        pool = CampusConsole.ask("Enter one lab pool per IP family for the EVPN preview or - for comparison only: ")
        if pool == "-":
            return None
        protected = CampusConsole.ask("Protected prefixes, including management, transit, and inherited routes: ")
        return FabricPool.optional(components, pool, protected)

    def _choices(self, survey: DeviceSurvey) -> DeviceChoices:
        """Refuse to reinterpret an earlier choice against a changed list."""
        scope = survey.scope
        selection = DeviceSelectionCli(self, DeviceSelector().resolve).run(scope.source.site_id, survey.source)
        if not selection.device_ids:
            raise PreviewError(selection.reason)
        components = ComponentSelectionCli(self).run()
        if not components.components:
            raise PreviewError(components.reason)
        pool = self._pool(components.components)
        request = DeviceRequest(scope.source.site_id, selection.device_ids, ())
        return DeviceChoices(request, components.components, pool)

    @staticmethod
    def device_map(flow: SwitchFlow, scope: CampusScope, *, build: bool = False) -> str | BuildDisplay:
        """Keep ordinary mapping read-only. Only an explicit build can request a decision."""
        survey = flow.inventory(scope)
        if not survey.lab:
            raise PreviewError("The lab has no devices to map.")
        for label, devices in (("Source", survey.source), ("Lab", survey.lab)):
            print(f"{label} devices:")
            print("\n".join(DeviceSelectionCli.numbered(devices)))
        print("Use matching models. Include all switches in one topology if you select switches.")
        pairs = CampusConsole.ask("Enter source:lab pairs separated by commas, such as 1:2,2:1: ")
        if build:
            name = CampusConsole.ask("EVPN build name (starts with lab-): ")
            pool = CampusConsole.ask("Lab pool (one prefix per IP family): ")
            protected = CampusConsole.ask("Protected prefixes, including all lab management and transit routes: ")
            print("Checking the mapped switches, both sites, EVPN infrastructure, and lab protections.")
            return flow.build_review(survey, pairs, name, FabricPool(pool, protected))
        print("Checking both inventories and any selected EVPN links. No device will change.")
        return "\n".join(flow.device_map(survey, pairs))

    def compare(self, flow: SwitchFlow, scope: CampusScope) -> SwitchDisplay | ProfileDisplay | None:
        """Repeat the selected comparison before requesting an independent administrator review."""
        print("Reading all device types at the source and lab sites.")
        survey = flow.inventory(scope)
        choices = self._choices(survey)
        print("Checking both site inventories again.")
        if flow.inventory(scope) != survey:
            raise PreviewError("The device inventory changed. Select the sites and devices again.")
        self._progress(choices)
        lines, plan = flow.compare(survey, choices)
        for line in lines:
            print(line.encode("ascii", "backslashreplace").decode("ascii"))
        if plan is None:
            return None
        name, decision = self._offer(plan)
        if name == "-":
            return None
        print("Checking both inventories, the selected settings, and the address map again.")
        if flow.inventory(scope) != survey or flow.compare(survey, choices) != (lines, plan):
            raise PreviewError("The comparison changed. Select the sites and devices again.")
        if isinstance(plan, ProfilePlan):
            return flow.profile_review(plan, name)
        if decision == "site-profiles" and plan.profiles:
            return flow.profile_review(plan.profiles, name)
        return flow.selected_review(plan, name, new_site=decision == "new-site")

    @staticmethod
    def _progress(choices: DeviceChoices) -> None:
        """Describe only the reads required by the selected components."""
        if "networks" in choices.components:
            print("Reading both organization network lists. Checking routing references and conflicts.")
        if choices.pool:
            print("Checking lab EVPN pools, switch and gateway subnets, and router IDs before allocation.")
        if {"switch_templates", "gateway_templates"}.intersection(choices.components):
            print("Reading direct and derived template IDs at both sites.")

    @staticmethod
    def _offer(plan: SelectedPlan | ProfilePlan) -> tuple[str, str]:
        """Keep a normal lab name limited to templates, even when a new site is available."""
        if isinstance(plan, ProfilePlan):
            print(f"Review {plan.label}. Devices, organization networks, and EVPN remain unchanged.")
            print("Use at most 61 characters. The worker adds a suffix starting at -1 in source device order.")
        else:
            print(f"Review only the unattached {plan.label}. Devices, networks, and EVPN remain unchanged.")
        if plan.site_eligible:
            print("Alternatively, enter new-site to review a separate lab site with both new templates.")
        if isinstance(plan, SelectedPlan) and plan.profiles:
            print(f"Enter site-profiles to review {plan.profiles.label}, both templates, and a new site.")
        name = CampusConsole.ask("Enter a new lab- name for a separate review or - to finish: ")
        if plan.site_eligible and name == "new-site":
            return CampusConsole.ask("New lab- name for the site and both templates: "), name
        if name == "site-profiles" and isinstance(plan, SelectedPlan) and plan.profiles:
            return (
                CampusConsole.ask("New lab- base name for profiles, templates, and site (61 characters maximum): "),
                name,
            )
        return name, "default"


class SwitchConsole:
    """Keep the selected MSP and both sites in scope for one operation."""

    @staticmethod
    def select(flow: SwitchFlow, directory: PreviewDirectory) -> CampusScope:
        """Bind both organizations to one verified MSP before reading either site list."""
        choose = CampusConsole.choose
        print("Reading MSP grants for this login.")
        msp = choose("MSP", flow.choices(), directory)
        print("Reading organizations under the selected MSP.")
        choices = flow.choices(msp_id=msp)
        source = choose("Source organization (read only)", choices, directory)
        target = choose("Destination lab organization", choices, directory)
        print("Checking membership and reading sites in both organizations.")
        sites = flow.sites(msp, source, target).sites
        first = SiteScope(source, choose("Source site", sites[0], directory))
        second = SiteScope(target, choose("Destination lab site", sites[1], directory))
        return CampusScope(msp, first, second)

    @staticmethod
    def _direct(flow: SwitchFlow, sites: CampusScope, operation: str) -> SwitchDisplay | str:
        """Keep a direct template review or result lookup independent of a device comparison."""
        family = "gateway" if operation in ("gateway", "gateway-result") else "switch"
        if operation in ("site-result", "profile-result", "build-result"):
            family = operation.removesuffix("-result")
        label = "switch and gateway" if operation == "pair" else family
        resource = {"new-site": "new site and both templates", "site-result": "site", "profile-result": "profile"}.get(
            operation, "EVPN build" if operation == "build-result" else f"{label} template"
        )
        name = CampusConsole.ask(f"Lab {resource} name (starts with lab-): ")
        scope = SwitchScope(sites.msp, sites.source, sites.destination, name, family=family)
        if operation in ("switch", "gateway", "pair", "new-site"):
            if operation != "switch":
                print("Include each secondary IPv4 subnet in the source list. The auto option includes these subnets.")
            allocation = Allocation(
                CampusConsole.ask("Source prefixes (1 to 32) or auto for explicit template subnets: "),
                CampusConsole.ask("Lab pool (one prefix per IP family): "),
                CampusConsole.ask("Protected prefixes, including all lab management and transit routes: "),
            )
            scope = SwitchRequest(scope.msp, scope.source, scope.destination, scope.name, allocation, family=family)
            print(f"Reading settings for the {resource}. Checking lab networks, assignments, and names.")
        else:
            print(f"Reading the saved {resource} result. An unknown result can require a lab comparison.")
        return flow.inspect(scope, paired=operation == "pair", new_site=operation == "new-site")

    @staticmethod
    def run(directory: PreviewDirectory, operation: str, *, dry_run: bool) -> None:
        """Use the same exact decision prompt for all paths to an administrator review."""
        flow = SwitchFlow(directory.service, directory.token)
        sites = SwitchConsole.select(flow, directory)
        result: SwitchDisplay | ProfileDisplay | BuildDisplay | str | None
        if operation == "devices":
            result = InventoryConsole().compare(flow, sites)
        elif operation in ("map", "build"):
            result = InventoryConsole.device_map(flow, sites, build=operation == "build")
        else:
            result = SwitchConsole._direct(flow, sites, operation)
        if result is None:
            return
        if isinstance(result, str):
            print(result)
            return
        decision = result.terminal(dry_run=dry_run)
        print(result.progress(str(decision["name"])), flush=True)
        outcome = flow.submit(decision)
        if not outcome.successful:
            raise PreviewError(outcome.text)
        print(outcome.text)


def main(*, dry_run: bool = False) -> int:
    """Own the complete session lifetime, including cancellation and sign-in failure."""
    print("Campus fabric preview. Only a template, profile, or new site review with exact CONFIRM can change Mist.")
    try:
        service = CampusConsole.service()
        try:
            CampusConsole.preview(service, dry_run=dry_run)
        finally:
            service.close_all()
    except (KeyboardInterrupt, EOFError):
        print("Campus operation interrupted. If you confirmed creation, check the saved result before any new review.")
        return 1
    except PreviewError as error:
        LOGGER.error("The campus preview stopped before completion.")
        print(str(error))
        return 1
    except ValueError:
        LOGGER.error("The campus scope or private worker reply failed validation.")
        print("Check the MSP, both sites, the lab name, and the address fields.")
        return 1
    except (OSError, OperatorCleanupError, getpass.GetPassWarning) as error:
        LOGGER.error("Campus operator session failure: %s", type(error).__name__)
        print("The private session failed. Check the terminal and worker status.")
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Preview campus settings or review lab templates, profiles, and a site."
    )
    parser.add_argument("--dry-run", action="store_true", help="Show the review without an approval prompt.")
    raise SystemExit(main(dry_run=parser.parse_args().dry_run))
