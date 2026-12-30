"""Unit tests for business-authoritative CSV ingestion and matching."""

import logging  # Check that matching exposes no private values.
from pathlib import Path

import pytest  # Exercise each precedence rule with the same reference records.

from src.mist.resources.site.address_audit.business_authority_ingester import (
    BusinessAuthorityIngester,
    BusinessAuthorityRow,
)
from src.mist.resources.site.address_audit.models import AddressRow, MatchedSite


def _write_csv(path: Path, body: str) -> None:
    """Write helper CSV content to a temporary file path."""
    path.write_text(body, encoding="utf-8", newline="")  # Keep deterministic UTF-8 test fixtures.


class TestBusinessAuthorityIngester:
    """Loading, indexing, and unique-match lookup behavior."""

    @pytest.mark.parametrize(
        ("name", "street", "expected"),
        [
            ("Private Store", "20 Road Suite 2", "10 Road Suite 1"),  # The unique name takes priority.
            ("Shared", "20 Road Suite 2", "20 Road Suite 2"),  # Two names match but one suite matches.
            ("Shared", "10 Road", "10 Road Suite 1"),  # The customer building precedes the Mist building.
            ("Shared", "20 Road", "30 Road Suite 4"),  # Only the Mist building has a unique suite.
        ],
    )
    def test_unique_priority(self, name: str, street: str, expected: str, caplog: pytest.LogCaptureFixture) -> None:
        """Select the first unique business record without exposing the search keys."""
        ingester = BusinessAuthorityIngester()  # Use the real normalization and matching rules.
        records = [  # Two stores share a building and a name.
            ("Private Store", "10 Road Suite 1"),
            ("Shared", "20 Road Suite 2"),
            ("Shared", "20 Road Suite 3"),
            ("Other", "30 Road Suite 4"),
        ]
        rows = [BusinessAuthorityRow(*record, "Town", "FL", "33000") for record in records]  # Share the locality.
        index = ingester.build_index(rows)  # Keep duplicate candidates in the real index.
        row = AddressRow("1", "SSR130", street, "Town", "FL", "33000")  # Make the locality identical.
        mist = {"address": "30 Road", "city": "Town", "state": "FL", "zipcode": "33000"}  # Use the alternate ZIP key.
        site = MatchedSite(site_name=name, mist_address=mist)  # Supply a competing Mist building.
        with caplog.at_level(logging.DEBUG, logger=BusinessAuthorityIngester.__module__):  # Include internal logs.
            result = ingester.match(row, site, index)  # Check the decision and its diagnostics together.
        assert result["address"] == expected  # Do not bind the first of two ambiguous candidates.
        assert "Unique business address" in caplog.text  # Require evidence of the decision.
        assert all(value not in caplog.text for value in (name, "Road", "33000"))  # Protect each key.

    def test_load_merges_space_column(self, tmp_path):
        """Address + Space # become one street line when Space # is present."""
        csv_path = tmp_path / "T-Builder.csv"
        _write_csv(
            csv_path,
            "Site ID,SAP,Name,Address,Space #,City,State,Zip\n" "1,100,Store A,100 Main St,Suite 9,Town,FL,33000\n",
        )
        ingester = BusinessAuthorityIngester()
        rows = ingester.load(str(csv_path))
        assert len(rows) == 1
        assert rows[0].address == "100 Main St Suite 9"

    def test_match_by_full_address_unique(self, tmp_path):
        """A unique full-key hit returns an authoritative address dict."""
        csv_path = tmp_path / "T-Builder.csv"
        _write_csv(
            csv_path,
            "Site ID,SAP,Name,Address,Space #,City,State,Zip\n" "1,100,Store A,100 Main St,Suite 9,Town,FL,33000\n",
        )
        ingester = BusinessAuthorityIngester()
        rows = ingester.load(str(csv_path))
        index = ingester.build_index(rows)
        row = AddressRow(
            serial="1", model="SSR130", address="100 Main St Suite 9", city="Town", state="FL", zip_code="33000"
        )
        site = MatchedSite(
            site_id="s1", site_name="IAS0001", mist_address={"address": "100 Main St"}, match_strategy="serial"
        )
        matched = ingester.match(row, site, index)
        assert matched.get("address") == "100 Main St Suite 9"

    def test_match_ambiguous_returns_empty(self, tmp_path):
        """Two authority rows with the same key are treated as ambiguous (no auto-bind)."""
        csv_path = tmp_path / "T-Builder.csv"
        _write_csv(
            csv_path,
            "Site ID,SAP,Name,Address,Space #,City,State,Zip\n"
            "1,100,Store A,100 Main St,Suite 9,Town,FL,33000\n"
            "2,101,Store B,100 Main St,Suite 9,Town,FL,33000\n",
        )
        ingester = BusinessAuthorityIngester()
        rows = ingester.load(str(csv_path))
        index = ingester.build_index(rows)
        row = AddressRow(
            serial="1", model="SSR130", address="100 Main St Suite 9", city="Town", state="FL", zip_code="33000"
        )
        site = MatchedSite(
            site_id="s1", site_name="IAS0001", mist_address={"address": "100 Main St"}, match_strategy="serial"
        )
        matched = ingester.match(row, site, index)
        assert matched == {}
