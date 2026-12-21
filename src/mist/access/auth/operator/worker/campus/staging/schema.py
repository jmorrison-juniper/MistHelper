"""Keep the reviewed switch template and its two site scopes immutable inside one worker."""

import re
from dataclasses import dataclass
from typing import ClassVar

from src.interfaces.campus_clone.discovery.site.template_references import SiteTemplateReference
from src.interfaces.campus_clone.domain.selection import SelectionRules, SiteScope
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest


@dataclass(frozen=True, slots=True, repr=False)
class Allocation:
    """Record the exact lab inputs shown with the translated switch networks."""

    sources: str
    pool: str
    protected: str

    def __post_init__(self) -> None:
        """Reject malformed fields before reading either organization."""
        for text in (self.sources, self.pool, self.protected):
            if not isinstance(text, str) or not 1 <= len(text) <= 8192 or not text.isprintable():
                raise ValueError("Invalid address field.")


@dataclass(frozen=True, slots=True, repr=False)
class SwitchScope:
    """Identify a private result without asking the operator to retain the address plan."""

    msp: str
    source: SiteScope
    destination: SiteScope
    name: str

    def __post_init__(self) -> None:
        """Require two different organizations and sites before building any SDK path."""
        SelectionRules.validate_scope("source", self.source)
        SelectionRules.validate_scope("destination", self.destination)
        SelectionRules.require_distinct_scopes(self.source, self.destination)
        for scope in (self.source, self.destination):
            for key in (self.msp, scope.org_id, scope.site_id):
                if CampusRequest.identifier(key) != key:
                    raise ValueError("Use lowercase campus identifiers.")
        if not isinstance(self.name, str) or not re.fullmatch(r"lab-[A-Za-z0-9][A-Za-z0-9_-]{0,58}", self.name):
            raise ValueError("Use a new lab- template name.")


@dataclass(frozen=True, slots=True, repr=False)
class SwitchRequest(SwitchScope):
    """Require explicit address inputs for a new review, never a caller-supplied write body."""

    allocation: Allocation

    def __post_init__(self) -> None:
        """Verify both sites before accepting the allocation for translation."""
        SwitchScope.__post_init__(self)  # A slotted dataclass replaces its class during decoration.
        if not isinstance(self.allocation, Allocation):
            raise ValueError("Supply the lab address inputs.")


@dataclass(frozen=True, slots=True, repr=False)
class SwitchReview:
    """Bind the displayed scope and translation to the original source and destination evidence."""

    request: SwitchRequest
    source: tuple[str, str]
    destination: tuple[str, str]
    source_template: tuple[str, str]
    prefixes: tuple[tuple[str, str], ...]
    body: str
    exclusions: tuple[str, ...]
    warning: ClassVar[str] = (
        "Warning: Another client can create a conflicting template after the final check. "
        "This operation creates one unattached template. It does not verify lab connectivity."
    )


@dataclass(frozen=True, slots=True, repr=False)
class Snapshot:
    """Keep inventory and original source evidence private, separate from the operator display."""

    review: SwitchReview
    original: str
    inventory: tuple[tuple[str, str], ...]
    assignment: SiteTemplateReference
    networks: tuple[tuple[str, str], ...]
    templates: tuple[tuple[str, str, str], ...]
