"""Keep the reviewed template family and its two site scopes immutable inside one worker."""

import json
import re
from dataclasses import dataclass, field, replace
from typing import ClassVar, Literal

from src.interfaces.campus_clone.discovery.evpn.schemas.records.topology import EvpnTopologyDetail
from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import CampusScope
from src.interfaces.campus_clone.discovery.inventory_pages.resources.service_policy import PolicyLinks
from src.interfaces.campus_clone.discovery.site.template_references import SiteTemplateReference, SiteTemplateReferences
from src.interfaces.campus_clone.domain.plan.source import SourceEvidence, SwitchIds


@dataclass(frozen=True, slots=True, repr=False)
class Allocation:
    """Record the exact lab inputs shown with the translated switch networks."""

    sources: str
    pool: str
    protected: str
    evidence: SourceEvidence | None = None

    def __post_init__(self) -> None:
        """Reject malformed fields before reading either organization."""
        if self.evidence is not None and (not isinstance(self.evidence, SourceEvidence) or self.sources == "auto"):
            raise ValueError("A selected review requires the original fabric ranges.")
        for text in (self.sources, self.pool, self.protected):
            if not isinstance(text, str) or not 1 <= len(text) <= 8192 or not text.isprintable():
                raise ValueError("Invalid address field.")


@dataclass(frozen=True, slots=True, repr=False)
class SwitchScope(CampusScope):
    """Identify a private result without asking the operator to retain the address plan."""

    name: str
    family: str = field(kw_only=True)

    def __post_init__(self) -> None:
        """Require two different organizations and sites before building any SDK path."""
        CampusScope.__post_init__(self)  # A slotted dataclass replaces its class during decoration.
        if self.family not in ("switch", "gateway", "site", "profile", "build"):
            raise ValueError("Select a switch, gateway, site, profile, or build result.")
        if not isinstance(self.name, str) or not re.fullmatch(r"lab-[A-Za-z0-9][A-Za-z0-9_-]{0,58}", self.name):
            raise ValueError("Use a new lab- template name.")

    @property
    def collection(self) -> str:
        """Use the same document section for translation and independent display checks."""
        if self.family not in ("switch", "gateway"):
            raise ValueError("This resource is not a template collection.")
        return "network_templates" if self.family == "switch" else "gateway_templates"


@dataclass(frozen=True, slots=True, repr=False)
class BuildRequest(SwitchScope):
    """Accept only paired device IDs and manual protections, never an EVPN body or a persistence flag."""

    allocation: Allocation
    members: tuple[str, ...]
    targets: tuple[str, ...]

    def __post_init__(self) -> None:
        """Keep the two identity sets disjoint and require one target per source switch."""
        SwitchScope.__post_init__(self)
        if (
            not isinstance(self.allocation, Allocation)
            or not isinstance(self.members, tuple)
            or not isinstance(self.targets, tuple)
        ):
            raise ValueError("Use immutable switch pairs and a validated allocation.")
        if self.family != "build" or self.allocation.sources != "auto" or self.allocation.evidence is not None:
            raise ValueError("Use automatic infrastructure discovery for an EVPN build.")
        if not 2 <= len(self.members) == len(self.targets) <= 100:
            raise ValueError("Map two to 100 switches for generation.")
        SwitchIds.required([*self.members, *self.targets])


@dataclass(frozen=True, slots=True, repr=False)
class SwitchRequest(SwitchScope):
    """Require explicit address inputs for a new review, never a caller-supplied write body."""

    allocation: Allocation

    def __post_init__(self) -> None:
        """Verify both sites before accepting the allocation for translation."""
        SwitchScope.__post_init__(self)  # A slotted dataclass replaces its class during decoration.
        if self.family not in ("switch", "gateway") or not isinstance(self.allocation, Allocation):
            raise ValueError("Supply the lab address inputs.")

    def gateway_request(self) -> SwitchRequest:
        """Use one source, target, name, and allocation for both template families."""
        return replace(self, family="gateway")


@dataclass(frozen=True, slots=True, repr=False)
class PolicyRequest(SwitchRequest):
    """Bind one unattached gateway to the translated services in the selected comparison."""

    service_digest: str
    gateways: tuple[str, ...]

    def __post_init__(self) -> None:
        """Reject manual allocations and requests for other resource types."""
        SwitchRequest.__post_init__(self)
        SourceEvidence.validate(self.service_digest)
        if not isinstance(self.gateways, tuple) or not self.gateways or SwitchIds.parse(self.gateways) != self.gateways:
            raise ValueError("Select the source gateways for the application review.")
        evidence = self.allocation.evidence
        if self.family != "gateway" or evidence is None or evidence.switches or evidence.router_plan is not None:
            raise ValueError("Select a gateway and compare its application policies first.")

    def check_devices(self, rows: object) -> None:
        """Require each selected ID to remain a gateway in the fresh source inventory."""
        if not isinstance(rows, list):
            raise ValueError("The source inventory is unavailable.")
        gateways = {row["id"] for row in rows if isinstance(row, dict) and row.get("type") == "gateway"}
        if not gateways.issuperset(self.gateways):
            raise ValueError("The selected gateways are not in the source inventory.")


@dataclass(frozen=True, slots=True, repr=False)
class PolicyPairRequest(SwitchRequest):
    """Bind the switch decision to a single verified gateway and its service dependencies."""

    service_digest: str
    gateways: tuple[str, ...]
    members: tuple[str, ...]

    def __post_init__(self) -> None:
        """Reject incomplete pairs before reading either organization."""
        SwitchRequest.__post_init__(self)
        if self.family != "switch" or not self.members or SwitchIds.parse(self.members) != self.members:
            raise ValueError("Select the source switches for the application review.")
        self.gateway_request()  # Validate the service evidence before either template is available.
        SwitchIds.parse(self.members + self.gateways)  # The two selections share one device limit.

    def gateway_request(self) -> PolicyRequest:
        """Never accept a second address map or a second destination from the caller."""
        return PolicyRequest(
            self.msp,
            self.source,
            self.destination,
            self.name,
            self.allocation,
            self.service_digest,
            self.gateways,
            family="gateway",
        )

    def check_devices(self, rows: object) -> None:
        """Use the same fresh inventory to verify both sets of selected IDs."""
        if not isinstance(rows, list):
            raise ValueError("The source inventory is unavailable.")
        self.gateway_request().check_devices(rows)
        switches = {row["id"] for row in rows if isinstance(row, dict) and row.get("type") == "switch"}
        if not switches.issuperset(self.members):
            raise ValueError("The selected switches are not in the source inventory.")


@dataclass(frozen=True, slots=True, repr=False)
class ProfileRequest(SwitchScope):
    """Bind every requested device projection to the numbered profile targets."""

    allocation: Allocation
    topology: str
    members: tuple[str, ...]

    def __post_init__(self) -> None:
        """Refuse template requests and incomplete source evidence before any API call."""
        SwitchScope.__post_init__(self)
        if self.family != "profile" or len(self.name) > 61 or not isinstance(self.allocation, Allocation):
            raise ValueError("Use a lab- profile base name with at most 61 characters.")
        SwitchIds.required([self.topology])
        if SwitchIds.required(list(self.members)) != self.members:
            raise ValueError("Supply an immutable switch selection.")
        SwitchIds.required(list(self.identifiers))  # Reject mixed roles for the same source ID.

    @property
    def identifiers(self) -> tuple[str, ...]:
        """Number switch interfaces first, then the two routers in source order."""
        evidence = self.allocation.evidence
        if evidence is None:
            raise ValueError("Missing profile evidence.")
        if evidence.switches and (evidence.switches != self.members or len(self.members) > 5):
            raise ValueError("Select one to five switches in the original order.")
        pair = evidence.router_plan
        return evidence.switches + ((pair.first, pair.second) if pair else ())

    @property
    def kind(self) -> str:
        """Derive the type from the verified selection instead of a separate caller field."""
        evidence = self.allocation.evidence
        if not evidence or not evidence.switches:
            return "gateway"
        return "combined" if evidence.router_plan else "switch"

    @property
    def reference_prefix(self) -> str:
        """Bind the expected outcome count to the private approval."""
        if self.kind == "gateway":
            return "profiles-"
        namespace = "combined" if self.kind == "combined" else "switches"
        return f"{namespace}-{len(self.identifiers)}-"

    def targets(self) -> tuple[SwitchScope, ...]:
        """Reserve each full profile name independently of sites and templates."""
        return tuple(
            SwitchScope(self.msp, self.source, self.destination, f"{self.name}-{number}", family="profile")
            for number in range(1, len(self.identifiers) + 1)
        )


@dataclass(frozen=True, slots=True, repr=False)
class SiteProfileRequest(ProfileRequest):
    """Derive all three site actions from the same reviewed profile inputs."""

    def __post_init__(self) -> None:
        """Never expand a single device family into a campus decision."""
        ProfileRequest.__post_init__(self)
        if self.kind != "combined":
            raise ValueError("A site with profiles requires switches and two gateways.")

    @property
    def reference_prefix(self) -> str:
        """Keep a site decision distinct from a profile-only decision of the same size."""
        return f"campus-{len(self.identifiers)}-"

    def template_request(self) -> SwitchRequest:
        """Do not accept another scope, name, or address map for the site."""
        return SwitchRequest(self.msp, self.source, self.destination, self.name, self.allocation, family="switch")


@dataclass(frozen=True, slots=True, repr=False)
class ProfileAction:
    """Keep a canonical device profile and its own reservation together."""

    request: SwitchScope
    body: str
    kind: Literal["switch", "gateway"]

    @classmethod
    def build(
        cls, scope: SwitchScope, kind: Literal["switch", "gateway"], settings: dict[str, object]
    ) -> ProfileAction:
        """Use the same device type for the request body and the expected directory entry."""
        body = {**settings, "name": scope.name, "type": kind}
        return cls(scope, json.dumps(body, sort_keys=True, allow_nan=False), kind)


@dataclass(frozen=True, slots=True, repr=False)
class TemplateOrigin:
    """Expose the selected template and aggregate site counts without exposing other sites."""

    identity: tuple[str, str]
    usage: tuple[int, int]
    derived_only: bool

    def lines(self, family: str) -> tuple[str, ...]:
        """Label direct use separately from the uncertainty in the site list."""
        identifier, name = self.identity
        direct, missing = self.usage
        origin = "derived only" if self.derived_only else "direct"
        return (
            f"Source {family} template: {name} ({identifier})",
            f"Source {family} assignment: {origin}.",
            f"Direct source sites for the {family} template: {direct}. Other sites without the field: {missing}.",
        )


@dataclass(frozen=True, slots=True, repr=False)
class SwitchReview:
    """Bind the displayed scope and translation to the original source and destination evidence."""

    request: SwitchRequest
    source: tuple[str, str]
    destination: tuple[str, str]
    source_template: TemplateOrigin
    prefixes: tuple[tuple[str, str], ...]
    body: str
    exclusions: tuple[str, ...]
    warning: ClassVar[str] = (
        "Warning: Another client can create a conflicting template after the final check. "
        "This operation creates one unattached template. It does not verify lab connectivity."
    )


@dataclass(frozen=True, slots=True, repr=False)
class PolicyReview(SwitchReview):
    """Show the expanded rules and identify the rules that retain an organization link."""

    services: tuple[str, ...]
    linked: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, repr=False)
class PairedReview:
    """Require the same address map and scope at both ends of the private pipe."""

    switch: SwitchReview
    gateway: SwitchReview
    warning: ClassVar[str] = (
        "Warning: Another client can create a conflict after each check. "
        "The two creations are independent. One can succeed without the other. "
        "Neither template changes a site assignment or verifies lab connectivity."
    )

    def __post_init__(self) -> None:
        """Only the template family and its own source and destination settings can differ."""
        first, second = self.switch, self.gateway
        if first.request.family != "switch" or second.request != first.request.gateway_request():
            raise ValueError("The two template requests do not match.")
        if isinstance(first.request, PolicyPairRequest) and (
            isinstance(self, SiteReview) or not isinstance(second, PolicyReview)
        ):
            raise ValueError("Review the policy pair without a site assignment.")
        if (first.source, first.destination) != (second.source, second.destination):
            raise ValueError("The organization or site labels changed.")
        if first.prefixes != second.prefixes or first.exclusions != second.exclusions:
            raise ValueError("The two address plans do not match.")


@dataclass(frozen=True, slots=True, repr=False)
class SiteReview(PairedReview):
    """Bind a separate site decision to both exact template bodies and the original directory."""

    directory: tuple[tuple[str, str], ...]
    warning: ClassVar[str] = (
        "Warning: Another client can create a conflict after each check. "
        "Only two verified templates permit the new site. If creation stops, successful templates remain. "
        "The new site can inherit organization defaults. No device moves. This does not deploy EVPN."
    )

    @property
    def request(self) -> SwitchScope:
        """Keep site history separate from both template reservations."""
        scope = self.switch.request
        return SwitchScope(scope.msp, scope.source, scope.destination, scope.name, family="site")

    @property
    def body(self) -> str:
        """Fingerprint the reviewed dependencies before Mist assigns the two identifiers."""
        return json.dumps((self.switch.body, self.gateway.body, self.directory), allow_nan=False)


@dataclass(frozen=True, slots=True, repr=False)
class LabEvidence:
    """Bind all private destination address sources to the same review."""

    networks: tuple[tuple[str, str], ...]
    templates: tuple[tuple[str, str, str], ...]
    gateways: tuple[tuple[str, str, str], ...]
    infrastructure: tuple[tuple[EvpnTopologyDetail, ...], frozenset[str]]
    exclusions: tuple[str, ...]

    def require_membership(self, family: str, inventory: tuple[tuple[str, str], ...]) -> None:
        """Reject a stale or foreign detail even when its name does not collide."""
        names = dict(inventory)
        records = self.templates if family == "switch" else self.gateways
        if any(names.get(identifier) != name for identifier, name, _ in records):
            raise ValueError("The lab template list does not match the site.")


@dataclass(frozen=True, slots=True, repr=False)
class SourceSnapshot:
    """Keep the original settings, derived settings, and exact site membership inside the worker."""

    original: str
    projection: str
    consumers: frozenset[tuple[str, SiteTemplateReference]]


@dataclass(frozen=True, slots=True, repr=False)
class LabAssignments:
    """Bind both families to the same lab site pages without exporting other site IDs."""

    selected: SiteTemplateReferences
    listed: frozenset[tuple[str, SiteTemplateReference]]

    def require_membership(self, family: str, inventory: tuple[tuple[str, str], ...]) -> None:
        """Reject a dangling reference that could match the ID of a new template."""
        key = "networktemplate_id" if family == "switch" else "gatewaytemplate_id"
        identifiers = dict(inventory)
        for _, reference in self.listed:
            if reference.field_name == key and reference.template_id and reference.template_id not in identifiers:
                raise ValueError("A direct lab assignment is absent from the template list.")


@dataclass(frozen=True, slots=True, repr=False)
class PolicyEvidence:
    """Bind both private policy directories and the verified service definitions to one decision."""

    records: tuple[tuple[str, str], ...] = ()
    source: PolicyLinks = PolicyLinks()
    lab: PolicyLinks = PolicyLinks()


@dataclass(frozen=True, slots=True, repr=False)
class Snapshot:
    """Keep inventory and original source evidence private, separate from the operator display."""

    review: SwitchReview
    source: SourceSnapshot
    inventory: tuple[tuple[str, str], ...]
    assignment: LabAssignments
    lab: LabEvidence
    peer_prefixes: tuple[str, ...]
    dependencies: PolicyEvidence = PolicyEvidence()

    def submission(self) -> SwitchReview:
        """Use the same private body for the journal, POST, and independent comparison."""
        if not self.dependencies.lab.records:
            return self.review
        return replace(self.review, body=self.dependencies.lab.submission(self.review.body))
