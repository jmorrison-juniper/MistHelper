"""Wire the MSP organization discovery from its concrete collaborators.

This is the only module that names the concrete rules, validator, and reader together. The SDK read
function is the default, and a test can pass a fake read function.
"""

from mistapi.api.v1.msps import orgs as msp_orgs_api

from src.interfaces.campus_clone.discovery.msp_orgs.behavior.page_validator import MspOrgResponseValidator
from src.interfaces.campus_clone.discovery.msp_orgs.behavior.reader import MspOrgDiscovery
from src.interfaces.campus_clone.discovery.msp_orgs.rules.entries import EntryRules, UniqueIdRules
from src.interfaces.campus_clone.discovery.msp_orgs.rules.field_rules import FieldRules
from src.interfaces.campus_clone.discovery.msp_orgs.rules.page_shape import PageShapeRules
from src.interfaces.campus_clone.discovery.msp_orgs.rules.status import ResponseStatusRules
from src.interfaces.campus_clone.discovery.msp_orgs.schema.read_protocols import MspOrgListFunction


class MspOrgDiscoveryComposition:
    """Build the MSP organization reader from its default collaborators around one read function."""

    def __init__(self, list_function: MspOrgListFunction = msp_orgs_api.listMspOrgs) -> None:
        """Store the read function that the request uses. The default is the Mist SDK call."""
        self._list_function = list_function  # Read-only function that performs the single request

    def discovery(self) -> MspOrgDiscovery:
        """Return an MSP organization reader that uses freshly composed collaborators."""
        fields = FieldRules()  # Shared identifier and text checks for the request and the entries
        validator = MspOrgResponseValidator(
            ResponseStatusRules(), PageShapeRules(), EntryRules(fields), fields, UniqueIdRules()
        )  # Validator whose status, shape, entry, and uniqueness checks are injected
        return MspOrgDiscovery(self._list_function, validator, fields)
