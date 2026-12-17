"""Wire the site list discovery from its concrete collaborators.

This is the only module that names the concrete rules, validator, and reader together. The SDK read
function is the default, and a test can pass a fake read function.
"""

from mistapi.api.v1.orgs import sites as org_sites_api

from src.interfaces.campus_clone.discovery.site.site_list.behavior.page_validator import SiteResponseValidator
from src.interfaces.campus_clone.discovery.site.site_list.behavior.reader import SiteDiscovery
from src.interfaces.campus_clone.discovery.site.site_list.rules.field_rules import FieldRules
from src.interfaces.campus_clone.discovery.site.site_list.rules.inventory import InventoryRules
from src.interfaces.campus_clone.discovery.site.site_list.rules.page_shape import PageShapeRules, ResponseStatusRules
from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.headers import HeaderRules
from src.interfaces.campus_clone.discovery.site.site_list.rules.paging.paging_math import PagingMath
from src.interfaces.campus_clone.discovery.site.site_list.schema.read_protocols import SiteListFunction


class SiteDiscoveryComposition:
    """Build the site reader from its default collaborators around one read function."""

    def __init__(self, list_function: SiteListFunction = org_sites_api.listOrgSites) -> None:
        """Store the read function that every page request uses. The default is the Mist SDK call."""
        self._list_function = list_function

    def discovery(self) -> SiteDiscovery:
        """Return a site reader that uses freshly composed collaborators."""
        paging = PagingMath()
        fields = FieldRules()
        validator = self._page_validator(paging, fields)
        return SiteDiscovery(self._list_function, validator, fields, InventoryRules(paging))

    @staticmethod
    def _page_validator(paging: PagingMath, fields: FieldRules) -> SiteResponseValidator:
        """Return a page validator whose status, header, and shape checks are injected."""
        return SiteResponseValidator(ResponseStatusRules(), HeaderRules(), PageShapeRules(paging), fields)
