"""Validate one SDK response and convert each organization entry into a record."""

import logging  # Record each validation step for operators

from src.interfaces.campus_clone.discovery.msp_orgs.schema.check_protocols import (
    EntryCheck,
    FieldCheck,
    PageShapeCheck,
    ResponseStatusCheck,
    UniqueIdCheck,
)
from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspOrgRecord

LOGGER = logging.getLogger(__name__)  # Module logger for response validation progress


class MspOrgResponseValidator:
    """Validate one SDK response and convert each organization entry into a record."""

    def __init__(
        self,
        status: ResponseStatusCheck,
        shape: PageShapeCheck,
        entries: EntryCheck,
        fields: FieldCheck,
        uniqueness: UniqueIdCheck,
    ) -> None:
        """Store the injected checks for the status, the page shape, the entries, the fields, and the IDs."""
        self._status = status  # Check that the SDK response has HTTP 200
        self._shape = shape  # Check that the response has a list body
        self._entries = entries  # Check the object, the owner, and the groups of each entry
        self._fields = fields  # Check the organization ID and the name of each entry
        self._uniqueness = uniqueness  # Check that no organization ID repeats

    def validate(self, response: object, msp_id: str) -> tuple[MspOrgRecord, ...]:
        """Return the organization records. Raise MspOrgDiscoveryError for any missing or malformed evidence."""
        LOGGER.info("Validating the MSP organization list response")  # Log before the checks run
        self._status.require_success_status(response)  # Reject every status other than HTTP 200
        entries = self._shape.require_entry_list(getattr(response, "data", None))  # Reject a body that is not a list
        records = self._parse_entries(entries, msp_id)  # Convert each entry into a checked record
        self._uniqueness.require_unique_ids(records)  # Reject a repeated organization ID
        LOGGER.debug("Validated %d organization entries", len(records))  # Log the count of accepted entries
        return records

    def validate_all(self, records: tuple[MspOrgRecord, ...]) -> None:
        """Reject an organization ID that appears in more than one page."""
        self._uniqueness.require_unique_ids(records)  # Reject duplicate IDs across the completed walk

    def _parse_entries(self, entries: list[object], msp_id: str) -> tuple[MspOrgRecord, ...]:
        """Convert every entry in order. Stop at the first malformed entry."""
        records: list[MspOrgRecord] = []  # Collect the accepted records in response order
        for position, entry in enumerate(entries, start=1):  # Number entries from one for operator messages
            records.append(self._parse_entry(entry, msp_id, position))  # Validate and convert one entry
        return tuple(records)

    def _parse_entry(self, entry: object, msp_id: str, position: int) -> MspOrgRecord:
        """Validate one organization object and return its record."""
        entry_map = self._entries.require_object(entry, position)  # Each entry must be one JSON object
        org_id = self._fields.require_uuid(f"organization entry {position} id", entry_map.get("id"))  # Identify the org
        name = self._fields.require_text(f"organization entry {position} name", entry_map.get("name"))  # Name required
        reported = self._entries.check_msp_owner(entry_map, msp_id, position)  # Fail closed on a different MSP owner
        groups = self._entries.read_orggroup_ids(entry_map, position)  # Keep group metadata only when reported
        return MspOrgRecord(org_id=org_id, name=name, msp_id_reported=reported, orggroup_ids=groups)
