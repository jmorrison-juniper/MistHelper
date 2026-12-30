"""Business-authoritative CSV ingestion and lookup for menu option 195.

Loads the customer-provided business authority export (for example,
``T-Builder.csv``), normalizes address records, and exposes a deterministic
lookup keyed by site name and normalized address forms. The lookup is strictly
fail-safe: only unique matches are returned, while ambiguous collisions are
ignored so no row can be auto-bound to the wrong storefront.
"""

from __future__ import annotations  # PEP 604 union syntax on Python 3.13.

import csv  # Header-based CSV parsing for the business export.
import logging  # Action logging before/after every operation (project NON-NEGOTIABLE).
import os  # Detect removal after the operator selects the file.
import re  # Address and key normalization.
from dataclasses import dataclass  # Typed value object for loaded business rows.

from src.mist.resources.site.address_audit.models import (
    AddressRow,
    MatchedSite,
)  # Existing menu-195 row/site dataclasses.
from src.mist.resources.site.address_audit.suite_patterns import (
    SUITE_PATTERN_CAPTURE as _SUITE_PATTERN,
)  # Shared suite detector for no-suite key normalization.

logger = logging.getLogger(__name__)  # Name the logger for this module so a reader can filter by source.


@dataclass(frozen=True)
class BusinessAuthorityRow:
    """One normalized row from the business-authoritative CSV export."""

    site_name: str  # Business display name column (header: Name).
    address: str  # Street line with optional space/suite merged in.
    city: str  # City from the authority file.
    state: str  # State/region code from the authority file.
    zip_code: str  # Postal code from the authority file.


class BusinessAuthorityIngester:
    """Load and index a business-authoritative CSV for per-row address hints."""

    def load(self, path: str) -> list[BusinessAuthorityRow]:
        """Load ``path`` and return normalized authority rows (empty on malformed body)."""
        logger.info("Reading the business address file.")  # Keep the name out of portal messages.
        if not os.path.isfile(path):  # Guard: prompt-selected path might still be missing on disk.
            logger.error("The business address file is missing.")  # Never include a customer path.
            raise FileNotFoundError("The business address file is missing.")  # Hide the submitted name.
        with open(path, encoding="utf-8-sig", newline="") as handle:  # utf-8-sig tolerates Excel/BOM exports.
            reader = csv.DictReader(handle)  # Header-aware parser for T-Builder-like exports.
            rows = [parsed for raw in reader if (parsed := self._parse_row(raw)) is not None]  # Normalize valid rows.
        logger.debug("Read %d business address rows.", len(rows))  # Report the count without the input name.
        return rows  # Return normalized authority rows for indexing.

    def build_index(self, rows: list[BusinessAuthorityRow]) -> dict[str, dict[str, list[BusinessAuthorityRow]]]:
        """Build lookup buckets keyed by name/full-address/no-suite-address."""
        logger.info("Indexing %d business address rows.", len(rows))  # Do not print customer data.
        by_name: dict[str, list[BusinessAuthorityRow]] = {}  # Normalized business name -> candidate authority rows.
        by_full: dict[str, list[BusinessAuthorityRow]] = {}  # Normalized full address key -> candidate rows.
        by_no_suite: dict[str, list[BusinessAuthorityRow]] = {}  # Normalized no-suite key -> candidate rows.
        for row in rows:  # Index every authority row into all supported key spaces.
            self._add_bucket(by_name, self._norm_key(row.site_name), row)  # Name key for direct-name matches.
            self._add_bucket(
                by_full, self._address_key(row.address, row.city, row.state, row.zip_code), row
            )  # Full key.
            self._add_bucket(  # Keep all rows for a building so ambiguity remains visible.
                by_no_suite,
                self._address_key(
                    self._strip_suite(row.address), row.city, row.state, row.zip_code
                ),  # Suite-stripped key.
                row,
            )
        logger.debug("Indexed %d distinct building keys.", len(by_no_suite))  # Report only the count.
        return {  # Keep the three matching rules independent.
            "by_name": by_name,
            "by_full": by_full,
            "by_no_suite": by_no_suite,
        }  # Single serializable lookup object.

    def match(
        self,
        row: AddressRow,
        site: MatchedSite,
        index: dict[str, dict[str, list[BusinessAuthorityRow]]],
    ) -> dict[str, str]:
        """Return one unique authoritative address dict for a row/site, or ``{}`` when ambiguous/none."""
        logger.info("Checking the business address index.")  # Keep lookup keys out of portal messages.
        name = self._norm_key(site.site_name or "")  # Prefer the name from the assigned site.
        locality = (row.city, row.state, row.zip_code)  # Use the same locality for both customer keys.
        buildings = index.get("by_no_suite", {})  # Ignore suites only after both stronger keys fail.
        match = (  # Stop at the first unique record. Never select an arbitrary duplicate.
            self._unique(index.get("by_name", {}), name)  # Check the name before the customer address.
            or self._unique(index.get("by_full", {}), self._address_key(row.address, *locality))  # Include the suite.
            or self._unique(buildings, self._address_key(self._strip_suite(row.address), *locality))  # Customer first.
            or self._unique(buildings, self._mist_building_key(site))  # Use Mist only as the last source.
        )
        logger.debug("Unique business address match: %s.", match is not None)  # Never log names or addresses.
        return self._to_address_dict(match) if match else {}  # Omit uncertain evidence from the resolver.

    @staticmethod
    def _unique(buckets: dict[str, list[BusinessAuthorityRow]], key: str) -> BusinessAuthorityRow | None:
        """Reject ambiguous keys so another key can identify the store."""
        records = buckets.get(key, [])  # A missing key supplies no business evidence.
        return records[0] if len(records) == 1 else None  # Do not depend on the input order.

    def _mist_building_key(self, site: MatchedSite) -> str:
        """Use the published site address when customer keys cannot identify one building."""
        mist = site.mist_address or {}  # Some sites have no address.
        return self._address_key(  # Match the same fields as the business index.
            self._strip_suite(str(mist.get("address", ""))),  # Ignore the existing suite.
            str(mist.get("city", "")),  # Distinguish streets in different cities.
            str(mist.get("state", "")),  # Distinguish cities in different states.
            str(mist.get("zip", mist.get("zipcode", ""))),  # Accept either Mist postal field.
        )

    def _parse_row(self, raw: dict[str, str]) -> BusinessAuthorityRow | None:
        """Normalize one authority CSV row. Skip rows with no usable street/city/state/zip."""
        site_name = (raw.get("Name") or "").strip()  # Business storefront name (may be blank on some exports).
        street = (raw.get("Address") or "").strip()  # Base street line from authority export.
        space = (raw.get("Space #") or "").strip()  # Separate suite/unit column in T-Builder exports.
        city = (raw.get("City") or "").strip()  # City field.
        state = (raw.get("State") or "").strip()  # State/region field.
        zip_code = (raw.get("Zip") or "").strip()  # ZIP/postal field.
        if not street or not city or not state:  # Reject rows missing basic geocoding identity.
            return None  # Skip incomplete rows. Caller keeps ingestion fail-soft.
        merged = self._merge_street_and_space(street, space)  # Build one street line with space/suite included.
        return BusinessAuthorityRow(  # Preserve the full suite for exact comparisons.
            site_name=site_name, address=merged, city=city, state=state, zip_code=zip_code
        )

    @staticmethod
    def _merge_street_and_space(street: str, space: str) -> str:
        """Merge Address + Space # once, avoiding duplicate suite tokens."""
        if not space:  # Nothing to merge from the dedicated suite/unit column.
            return street  # Keep the street as-is.
        if space.lower() in street.lower():  # Space value already embedded in street.
            return street  # Avoid duplicating the same suite/unit token.
        return " ".join([street, space]).strip()  # Append the authority suite token to the street.

    @staticmethod
    def _to_address_dict(row: BusinessAuthorityRow) -> dict[str, str]:
        """Convert an authority row into the resolver's standard address dict shape."""
        return {  # Common address shape reused by resolver + classifier.
            "address": row.address,  # Street line with suite/unit.
            "city": row.city,  # City.
            "state": row.state,  # State/region.
            "zip": row.zip_code,  # ZIP/postal code.
        }

    @staticmethod
    def _strip_suite(text: str) -> str:
        """Return ``text`` with the first suite/unit token removed for no-suite matching."""
        return re.sub(_SUITE_PATTERN, " ", text, flags=re.IGNORECASE).strip()  # Shared suite regex for consistency.

    @staticmethod
    def _address_key(street: str, city: str, state: str, zip_code: str) -> str:
        """Build a normalized address key for exact/equivalent matching."""
        parts = (street, city, state, zip_code)  # Keep the locality in both building keys.
        return BusinessAuthorityIngester._norm_key(" ".join(part for part in parts if part))  # Ignore absent fields.

    @staticmethod
    def _norm_key(text: str) -> str:
        """Lowercase and collapse punctuation/whitespace into a stable alnum key."""
        alnum = re.sub(r"[^a-z0-9]+", " ", text.lower())  # Keep only lowercase alnum tokens.
        return " ".join(alnum.split())  # Collapse whitespace into a deterministic key.

    @staticmethod
    def _add_bucket(
        buckets: dict[str, list[BusinessAuthorityRow]],
        key: str,
        row: BusinessAuthorityRow,
    ) -> None:
        """Append ``row`` to ``buckets[key]`` when ``key`` is non-empty."""
        if not key:  # Empty keys are non-discriminative and unsafe to index.
            return  # Skip blank bucket keys.
        buckets.setdefault(key, []).append(row)  # Append to the keyed candidate list.
