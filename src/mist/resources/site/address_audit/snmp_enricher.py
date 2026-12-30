"""SNMP location enrichment for the address-audit feature (1003-site-address-audit).

A Mist site often carries location data in two SNMP-related fields that are more
specific or more current than the main address: the ``snmp_location`` site
variable and the standard ``snmp_config.location`` setting. This enricher pulls
both for a site and returns the more authoritative non-empty value as an extra
matching/validation signal. It never raises on absence -- a site with neither
field simply yields ``None``.

The customer prefixes these values with their own SAP internal store code
(for example ``"S2SJB - 5550 N Military Trl ..."`` or ``"08806 - 2525 Howell Branch
Rd ..."``). That code is not part of the postal address, so it is stripped
before the value is returned -- the audit must never treat the store number as
part of the street.
"""

from __future__ import annotations  # PEP 604 union syntax on Python 3.13.

import logging  # Action logging before/after every operation (project NON-NEGOTIABLE).
import re  # Strip the leading SAP store-code prefix.
from typing import Any  # Loose typing for the Mist site record dict.

logger = logging.getLogger(__name__)  # Name the logger for this module so a reader can filter by source.

# Leading SAP store code: 3-7 alphanumerics followed by a hyphen separator, anchored at start.
# Matches "S2SJB - ", "08806 - ", "0542E - ", "T000I - ". Never strips a real street number
# because a bare house number is not followed by " - " in these records.
_SAP_PREFIX = re.compile(r"^\s*[A-Za-z0-9]{3,7}\s*-\s*")  # WHY: precompiled once at import time


class SNMPLocationEnricher:  # WHY: single-purpose class extracting SNMP location signals
    """Extract the best available SNMP location string from a Mist site record."""

    def enrich(self, site_record: dict[str, Any]) -> str | None:  # WHY: public entrypoint
        """Return the authoritative SNMP location for a site, or ``None`` if absent.

        ``snmp_config.location`` (set by the NOC) wins over the ``snmp_location``
        site variable (often set at provisioning) when both are present. The
        customer's SAP store-code prefix is stripped from whichever value wins.
        """
        logger.info("Checking the SNMP location fields.")  # Keep the site ID private.
        var_value = self._location(site_record.get("vars"), "snmp_location")  # Use when the setting is absent.
        config_value = self._location(site_record.get("snmp_config"), "location")  # Prefer the explicit setting.
        chosen = config_value or var_value  # Prefer the authoritative config value when present.
        cleaned = self._strip_store_prefix(chosen)  # Drop the SAP store code (not part of the address).
        source = self._describe_source(config_value, var_value)  # Which field won (for the log line).
        logger.debug("SNMP location source: %s.", source)  # Report only the field name.
        return cleaned  # De-prefixed location, or None when neither field is populated.

    @staticmethod
    def _strip_store_prefix(value: str | None) -> str | None:  # WHY: drop SAP store code prefix
        """Remove the customer's leading SAP store-code prefix (for example ``08806 - ``)."""
        if not value:  # Nothing to strip.
            return None  # Preserve the absent sentinel.
        stripped = _SAP_PREFIX.sub("", value).strip()  # Drop the anchored store-code prefix.
        return stripped or None  # Normalize an empty remainder back to None.

    @staticmethod
    def _location(section: object, field: str) -> str | None:
        """Accept only a text location so a malformed field cannot hide a usable second source."""
        if section is None:  # An absent optional section is not an error.
            return None  # This optional section has no location.
        if not isinstance(section, dict):  # Do not assume that a successful response has valid nested data.
            logger.warning("Invalid settings section for %s.", field)  # Do not log the response.
            return None  # Permit a valid alternate location.
        value = section.get(field)  # An absent field does not provide evidence.
        if value is not None and not isinstance(value, str):  # Reject nontext values before normalization.
            logger.warning("Invalid SNMP location type for %s.", field)  # Omit the rejected value.
            return None  # Retain the other source if it is valid.
        return (value or "").strip() or None  # Treat a blank field as absent.

    @staticmethod
    def _describe_source(config_value: str | None, var_value: str | None) -> str:  # WHY: name winning source
        """Return a human-readable label naming which SNMP source supplied the value."""
        if config_value:  # Config value is authoritative when present.
            return "snmp_config.location"  # NOC-set standard field.
        if var_value:  # Otherwise fall back to the site variable.
            return "vars.snmp_location"  # Provisioning-set variable.
        return "none"  # Neither field populated.
