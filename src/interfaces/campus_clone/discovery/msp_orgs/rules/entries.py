"""Entry checks for each organization object and the uniqueness of organization IDs."""

from collections.abc import Mapping  # Read response entries without trusting their exact type

from src.interfaces.campus_clone.discovery.msp_orgs.schema.check_protocols import FieldCheck
from src.interfaces.campus_clone.discovery.msp_orgs.schema.errors import MspOrgDiscoveryError
from src.interfaces.campus_clone.discovery.msp_orgs.schema.records import MspOrgRecord


class EntryRules:
    """Check one organization object, its owner, and its group list. Identifiers use the injected field checks."""

    def __init__(self, fields: FieldCheck) -> None:
        """Store the field checks that validate each identifier in an entry."""
        self._fields = fields  # Field checks for the owner and group identifiers

    @staticmethod
    def require_object(entry: object, position: int) -> Mapping[object, object]:
        """Return the entry when it is one JSON object. Raise MspOrgDiscoveryError otherwise."""
        if not isinstance(entry, Mapping):  # Each entry must be one JSON object
            raise MspOrgDiscoveryError(f"organization entry {position} must be an object")
        return entry

    def check_msp_owner(self, entry: Mapping[object, object], msp_id: str, position: int) -> bool:
        """Return True when the owner matches, False when the owner is missing, and raise on a mismatch."""
        owner = entry.get("msp_id")  # Read the owner that the entry reports, if any
        if owner is None:  # Missing owner metadata is recorded as missing, not guessed
            return False
        owner_id = self._fields.require_uuid(f"organization entry {position} msp_id", owner)  # Owner must be a UUID
        if owner_id.lower() != msp_id.lower():  # A different owner means the org is not managed by this MSP
            raise MspOrgDiscoveryError(f"organization entry {position} names a different MSP owner")
        return True

    def read_orggroup_ids(self, entry: Mapping[object, object], position: int) -> tuple[str, ...] | None:
        """Return the group IDs, or None when the response omits them. Never return a guessed empty list."""
        groups = entry.get("orggroup_ids")  # Read the group list when the response reports it
        if groups is None:  # Missing group metadata stays None
            return None
        if not isinstance(groups, list):  # Group IDs must arrive as a JSON array
            raise MspOrgDiscoveryError(f"organization entry {position} orggroup_ids must be a list")
        return tuple(
            self._fields.require_uuid(f"organization entry {position} orggroup id", group) for group in groups
        )  # Validate each group ID


class UniqueIdRules:
    """Reject a repeated organization ID within a page or across pages."""

    @staticmethod
    def require_unique_ids(records: tuple[MspOrgRecord, ...]) -> None:
        """Reject a repeated organization ID. Compare IDs without case, because UUID case is not significant."""
        seen: set[str] = set()  # Track each normalized ID that appeared so far
        for position, record in enumerate(records, start=1):  # Check entries in response order
            key = record.org_id.lower()  # Normalize the ID before the comparison
            if key in seen:  # A repeated ID means the response is inconsistent
                raise MspOrgDiscoveryError(f"organization entry {position} repeats an earlier organization ID")
            seen.add(key)  # Remember this ID for later entries
