"""Select labels for a manual preview without granting access to clone operations."""

import logging
from dataclasses import dataclass

from src.interfaces.campus_clone.cli.models import ScopeChoice
from src.interfaces.campus_clone.cli.validation import ChoiceValidator, SelectionValidationError
from src.interfaces.campus_clone.planning.addressing.placement.preview import PreviewError
from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService

LOGGER = logging.getLogger(__name__)
type Choices = tuple[ScopeChoice, ...]


@dataclass(frozen=True, repr=False)
class DirectoryPage:
    """Keep the available choices separate from the checked selection."""

    organizations: Choices
    sites: tuple[Choices, ...] = ()
    selected: Choices = ()

    @property
    def labels(self) -> tuple[str, ...]:
        """Show names and identifiers together because different sites can share a name."""
        if not self.selected:
            return ()
        return tuple(
            f"{side}: {org.name} ({org.scope_id}) / {site.name} ({site.scope_id})"
            for side, org, site in zip(("Source", "Destination"), self.organizations, self.selected, strict=True)
        )


@dataclass(frozen=True, repr=False)
class PreviewDirectory:
    """Use the existing operator directory and site projections, not a shared SDK session."""

    service: OperatorSessionService
    token: str

    def require_access(self) -> None:
        """Withhold late replies after sign-out or expiry."""
        status = self.service.status(self.token)
        if status.get("signed_in") is not True or status.get("msp_operator") is not True:
            raise PreviewError("The MSP session is unavailable. Sign in again.")

    def page(self, identifiers: tuple[str, ...]) -> DirectoryPage:
        """Rebuild choices from current reads instead of trusting submitted labels or earlier pages."""
        self.require_access()
        try:
            if len(identifiers) not in (0, 2, 4):
                raise SelectionValidationError("Incomplete selection.")
            for identifier in identifiers:
                ChoiceValidator.require_uuid("Selection", identifier)
            organizations = self._organizations()
            if not identifiers:
                return DirectoryPage(organizations)
            pair = self._pair((organizations, organizations), identifiers[:2])
            sites = tuple(self._sites(org.scope_id) for org in pair)
            selected = self._pair(sites, identifiers[2:]) if len(identifiers) == 4 else ()
            return DirectoryPage(pair, sites, selected)
        except SelectionValidationError:
            LOGGER.error("The campus directory selection failed validation.")
        raise PreviewError("Select two different organizations and sites from the current lists.")

    @staticmethod
    def _pair(lists: tuple[Choices, ...], identifiers: tuple[str, ...]) -> Choices:
        """Reject a foreign site even if the account can access both organizations."""
        pair = tuple(
            item
            for choices, identifier in zip(lists, identifiers, strict=True)
            for item in choices
            if item.scope_id == identifier
        )
        if len(pair) != 2:
            raise SelectionValidationError("A selection is no longer available.")
        ChoiceValidator.require_distinct("selection", pair[0], pair[1])
        return pair

    def _organizations(self) -> Choices:
        """Use only the fixed directory read across the account's MSP grants."""
        LOGGER.info("Reading organizations for a campus preview.")
        reply = self.service.run_licensing(self.token, "organizations", {})
        self.require_access()
        rows = reply.get("organizations")
        if reply.get("ok") is not True or reply.get("reason") != "organizations" or reply.get("discovery_errors") != []:
            raise PreviewError("Mist could not verify the organization list. Check access and try again.")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise PreviewError("Mist returned an invalid organization list.")
        choices = ChoiceValidator().org_choices([{"id": row.get("org_id"), "name": row.get("name")} for row in rows])
        LOGGER.debug("Received %d organization choices.", len(choices))
        if len(choices) < 2:
            raise PreviewError("The preview requires access to two different organizations.")
        return choices

    def _sites(self, organization: str) -> Choices:
        """The worker checks every parent ID before projecting only the site ID and name."""
        LOGGER.info("Reading sites for the selected organization.")
        reply = self.service.read_org_sites(self.token, organization)
        self.require_access()
        if reply.get("ok") is not True or reply.get("reason") != "read" or reply.get("truncated") is not False:
            raise PreviewError("Mist could not verify the full site list. Check access and the list size.")
        rows = reply.get("data")
        if not isinstance(rows, list) or not all(isinstance(row, dict) and set(row) == {"id", "name"} for row in rows):
            raise PreviewError("Mist returned an invalid site list.")
        choices = ChoiceValidator().site_choices([{**row, "org_id": organization} for row in rows], organization)
        LOGGER.debug("Received %d site choices.", len(choices))
        return choices
