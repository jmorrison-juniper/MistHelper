"""Validate one EVPN topology response before a caller uses any value from it.

The module checks the HTTP status, the body shape, and each field of the response. It fails closed
on a missing, malformed, or foreign value. Error messages name the field and never repeat a value
from the response, so untrusted text cannot reach an operator log through an error.
"""

from __future__ import annotations

import logging  # Record each validation step for operators
from collections.abc import Callable, Mapping  # Accept a projection behavior without a planning dependency

from .schemas.checks.identifiers import IdentifierRules
from .schemas.checks.mac import MacRules
from .schemas.checks.overrides import SwitchOverride
from .schemas.checks.switch import SwitchFieldRules
from .schemas.foundation.codes import HTTP_AUTH_FAILURES, HTTP_OK
from .schemas.foundation.errors import EvpnDiscoveryError
from .schemas.foundation.limits import MAX_POD, MAX_SWITCHES
from .schemas.records.scope import EvpnTopologyScope
from .schemas.records.topology import EvpnOptionsProjection, EvpnSwitchMember, EvpnTopologyDetail, EvpnTopologySummary

LOGGER = logging.getLogger(__name__)  # Module logger for validation progress


class FieldRules:
    """Check one field of a response. Each check raises EvpnDiscoveryError on failure."""

    @classmethod
    def require_same_org(cls, field_name: str, value: object, org_id: str) -> str:
        """Return the organization ID when it is a UUID that matches the requested organization."""
        checked = IdentifierRules.require_uuid(field_name, value)  # Reject a missing or malformed organization ID
        if checked.lower() != org_id.lower():  # Compare without case, because UUID case is not significant
            raise EvpnDiscoveryError(f"{field_name} names a different organization")
        return checked

    @classmethod
    def optional_uuid(cls, field_name: str, value: object) -> str | None:
        """Return None for a missing value, or the value when it is a UUID."""
        if value is None:  # A site identifier is optional, so a missing value stays None
            return None
        return IdentifierRules.require_uuid(field_name, value)  # A present value must be a UUID

    @staticmethod
    def optional_text(field_name: str, value: object) -> str | None:
        """Return None for a missing name, or the name when it is printable text."""
        if value is None:  # A display name is optional, so a missing name stays None
            return None
        if not isinstance(value, str) or not value.isprintable():  # Reject a name that is not printable text
            raise EvpnDiscoveryError(f"{field_name} must be printable text when present")
        return value

    @staticmethod
    def optional_bool(field_name: str, value: object) -> bool | None:
        """Return None for a missing flag, or the flag when it is a real boolean."""
        if value is None:  # A flag that the response omits stays None
            return None
        if not isinstance(value, bool):  # Reject strings and numbers that only look like flags
            raise EvpnDiscoveryError(f"{field_name} must be a boolean when present")
        return value


class ResponseRules:
    """Check the status and the body shape of one SDK response."""

    @staticmethod
    def require_success(response: object) -> None:
        """Require HTTP 200. A missing or non-integer status is never treated as success."""
        status = getattr(response, "status_code", None)  # Read the HTTP status that the SDK recorded
        if isinstance(status, bool) or not isinstance(status, int):  # Reject a missing or non-integer status
            raise EvpnDiscoveryError("response has no integer HTTP status code")
        if status == HTTP_OK:  # Only status 200 carries the topology body
            return
        if status in HTTP_AUTH_FAILURES:  # Name authorization failures so operators check the token rights
            raise EvpnDiscoveryError(
                f"Mist denied the EVPN topology read with HTTP {status}, so authorization is missing"
            )
        if 400 <= status < 600:  # Client and server errors both mean that the read failed
            raise EvpnDiscoveryError(f"Mist returned HTTP {status} for the EVPN topology read")
        raise EvpnDiscoveryError(f"Mist returned unexpected HTTP status {status}")

    @staticmethod
    def body_list(response: object) -> list[object]:
        """Return the body when it is a JSON array. Any other shape is rejected."""
        data = getattr(response, "data", None)  # Read the parsed body that the SDK recorded
        if not isinstance(data, list):  # The list endpoint defines a JSON array
            raise EvpnDiscoveryError("response body must be a list of EVPN topologies")
        return data

    @staticmethod
    def body_object(response: object) -> Mapping[str, object]:
        """Return the body when it is one JSON object. Any other shape is rejected."""
        data = getattr(response, "data", None)  # Read the parsed body that the SDK recorded
        if not isinstance(data, Mapping) or "error" in data:  # A partial error body cannot prove membership.
            raise EvpnDiscoveryError("response body must be one EVPN topology object")
        return data


class TopologyListValidator:
    """Validate one list page and convert each topology entry into a summary."""

    def validate_page(
        self,
        response: object,
        org_id: str,
        page_number: int,
        page_size: int,
    ) -> tuple[EvpnTopologySummary, ...]:
        """Return the summaries of one page. Raise EvpnDiscoveryError for any invalid evidence."""
        LOGGER.info("Validating EVPN topology list page %d", page_number)  # Log before the checks run
        ResponseRules.require_success(response)  # Reject every status other than HTTP 200
        entries = ResponseRules.body_list(response)  # Reject a body that is not a JSON array
        if len(entries) > page_size:  # The server must not return more entries than the request allowed
            raise EvpnDiscoveryError(
                f"page {page_number} holds {len(entries)} entries, above the requested page size of {page_size}"
            )
        summaries = tuple(
            self.parse_entry(entry, org_id, position) for position, entry in enumerate(entries, start=1)
        )  # Convert each entry in order and stop at the first invalid one
        LOGGER.debug("Validated %d EVPN topology entries on page %d", len(summaries), page_number)  # Log the count
        return summaries

    @staticmethod
    def parse_entry(entry: object, org_id: str, position: int) -> EvpnTopologySummary:
        """Validate one list entry and return its summary."""
        if not isinstance(entry, Mapping) or "error" in entry:  # An error row cannot prove site ownership.
            raise EvpnDiscoveryError(f"topology entry {position} must be an object")
        return EvpnTopologySummary(
            topology_id=IdentifierRules.require_uuid(f"topology entry {position} id", entry.get("id")),  # Identify it
            org_id=FieldRules.require_same_org(f"topology entry {position} org_id", entry.get("org_id"), org_id),
            name=FieldRules.optional_text(f"topology entry {position} name", entry.get("name")),  # Keep a name
            site_id=FieldRules.optional_uuid(f"topology entry {position} site_id", entry.get("site_id")),
            for_site=FieldRules.optional_bool(f"topology entry {position} for_site", entry.get("for_site")),
        )


class TopologyDetailValidator:
    """Validate one detail response against its scope and convert its switch members into records."""

    def __init__(self, project_options: Callable[[object], EvpnOptionsProjection]) -> None:
        """Receive the options projection without importing its implementation."""
        self._project_options = project_options  # Keep the planning dependency at the composition boundary

    def validate(self, response: object, scope: EvpnTopologyScope) -> EvpnTopologyDetail:
        """Return the detail record. Raise EvpnDiscoveryError when the body names another topology or site."""
        LOGGER.info("Validating EVPN topology detail.")  # Keep selected identifiers out of worker logs.
        ResponseRules.require_success(response)  # Reject every status other than HTTP 200
        body = ResponseRules.body_object(response)  # Reject a body that is not one JSON object
        returned_id = IdentifierRules.require_uuid("topology id", body.get("id"))  # Read the identifier that came back
        if returned_id.lower() != scope.topology_id.lower():  # The body must describe the topology that was requested
            raise EvpnDiscoveryError("response names a different EVPN topology than the one requested")
        site = self.validate_scope(body, scope)
        switches = TopologyMembers.parse(body.get("switches"))
        detail = EvpnTopologyDetail(
            topology_id=returned_id,  # Identifier that matched the request
            org_id=FieldRules.require_same_org("org_id", body.get("org_id"), scope.org_id),  # Organization must match
            name=FieldRules.optional_text("topology name", body.get("name")),  # Keep a name when given
            site_id=site,
            switches=switches,
            settings=EvpnTopologyDetail.Settings(
                SwitchOverride.read(body, tuple(member.mac for member in switches)),
                SwitchFieldRules.pod_names(body),
            ),
            options=(
                self._project_options(body["evpn_options"])
                if "evpn_options" in body
                else EvpnOptionsProjection("absent", None)
            ),  # A missing field is not evidence of an empty configuration
        )
        LOGGER.debug("Validated EVPN topology detail with %d switch members", len(detail.switches))  # Log the count
        return detail

    @classmethod
    def validate_scope(cls, body: Mapping[str, object], scope: EvpnTopologyScope) -> str | None:
        """Check the site identifier and scope flag together before reading switches."""
        cls._require_scope_flag(body.get("for_site"), scope)
        return cls._require_site_match(body.get("site_id"), scope)

    @staticmethod
    def _require_scope_flag(value: object, scope: EvpnTopologyScope) -> None:
        """Accept an absent flag. A present flag must be a boolean that agrees with the scope."""
        if value is None:  # The live site response carried the flag, but no schema guarantees it
            return
        if not isinstance(value, bool):  # A present flag must be a real boolean
            raise EvpnDiscoveryError("topology for_site must be a boolean when present")
        if value != scope.for_site:  # The body must describe the same scope that the request routed to
            raise EvpnDiscoveryError("response scope does not match the requested topology scope")

    @staticmethod
    def _require_site_match(value: object, scope: EvpnTopologyScope) -> str | None:
        """Site-scoped bodies must name the scope's site. Organization-scoped bodies must name no site."""
        if not scope.for_site:  # Organization scope: the body must not carry a site
            if value is not None:
                raise EvpnDiscoveryError("organization-scoped response must not name a site")
            return None
        returned_site = IdentifierRules.require_uuid("topology site_id", value)  # Site scope needs a site
        if returned_site.lower() != str(scope.site_id).lower():  # The body must name the scoped site
            raise EvpnDiscoveryError("response names a different site than the requested scope")
        return returned_site


class TopologyMembers:
    """Validate the bounded member list independently of the topology owner."""

    @classmethod
    def parse(cls, value: object) -> tuple[EvpnSwitchMember, ...]:
        """Return the switch members. Reject a missing list, an excess count, or a repeated MAC address."""
        if not isinstance(value, list):  # The switch list is required, so a missing list is an error
            raise EvpnDiscoveryError("topology switches must be a list")
        if len(value) > MAX_SWITCHES:  # Reject an excess count instead of truncating the list
            raise EvpnDiscoveryError(f"topology holds more than {MAX_SWITCHES} switch members")
        members = tuple(
            cls.parse_member(entry, position) for position, entry in enumerate(value, start=1)
        )  # Convert each switch in order and stop at the first invalid one
        macs = [member.mac for member in members]  # Collect the normalized MAC addresses
        if len(set(macs)) != len(macs):  # Two members with one MAC address would be ambiguous
            raise EvpnDiscoveryError("two switch members repeat one MAC address")
        return members

    @staticmethod
    def parse_member(entry: object, position: int) -> EvpnSwitchMember:
        """Validate one switch member. Switch configuration is not copied into the record."""
        if not isinstance(entry, Mapping) or "error" in entry:  # Refuse partial member settings.
            raise EvpnDiscoveryError(f"switch member {position} must be an object")
        return EvpnSwitchMember(
            mac=MacRules.require_mac(f"switch member {position} mac", entry.get("mac")),  # Identify the switch
            role=SwitchFieldRules.require_role(f"switch member {position} role", entry.get("role")),
            pod=SwitchFieldRules.optional_int(f"switch member {position} pod", entry.get("pod"), 1, MAX_POD),
            evpn_id=SwitchFieldRules.optional_int(f"switch member {position} evpn_id", entry.get("evpn_id"), 1, None),
            addresses=EvpnSwitchMember.Addresses(
                SwitchFieldRules.address(entry["router_id"], router=True) if "router_id" in entry else None,
                SwitchFieldRules.downlinks(entry),
            ),
            pods=SwitchFieldRules.pods(entry),
            links=EvpnSwitchMember.Links(
                SwitchFieldRules.optional_mac_list(f"switch member {position} uplinks", entry.get("uplinks")),
                SwitchFieldRules.optional_mac_list(f"switch member {position} downlinks", entry.get("downlinks")),
                SwitchFieldRules.optional_mac_list(f"switch member {position} esilaglinks", entry.get("esilaglinks")),
            ),
        )
