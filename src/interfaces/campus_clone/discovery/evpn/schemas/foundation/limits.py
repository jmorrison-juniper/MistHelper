"""Hold the fixed ceilings that bound one EVPN topology discovery."""

from __future__ import annotations

MAX_PAGE_SIZE = 1000  # Largest page size that this module requests, a project ceiling
MAX_PAGES = 100  # Hard ceiling on the number of list pages that one discovery may read
MAX_TOPOLOGIES = 10000  # Hard ceiling on the number of topologies that one discovery may accept
MAX_SWITCHES = 1000  # Hard ceiling on the number of switch members in one topology
MAX_POD = 255  # Largest pod number that the switch schema allows
