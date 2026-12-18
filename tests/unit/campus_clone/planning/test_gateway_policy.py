"""Verify the limited read-only gateway routing policy preview."""

from copy import deepcopy

import pytest

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.routing.gateway.policy import GatewayPolicyError, GatewayPolicyPlanner


class TestGatewayPolicyPreview:
    """Verify policy translation and safe rejection of unsupported settings."""

    def test_preserves_order_explicit_fields_and_source(self) -> None:
        """Translate policy prefixes without changing the source or authorizing writes."""
        source = {
            "terms": [
                {
                    "matching": {"prefix": ["10.0.1.0/24"], "network": ["campus"], "protocol": ["bgp"]},
                    "actions": {"accept": True},
                },
                {"matching": {"prefix": ["10.0.1.0/24", "10.0.2.0/24"]}, "actions": {"next_term": False}},
            ]
        }
        original = deepcopy(source)
        mapping = AddressTranslation("10.0.0.0/16", "192.168.0.0/16")
        preview = GatewayPolicyPlanner.preview(source, mapping.translate_subnet)
        assert preview.configuration == {
            "terms": [
                {
                    "matching": {"prefix": ["192.168.1.0/24"], "network": ["campus"], "protocol": ["bgp"]},
                    "actions": {"accept": True},
                },
                {"matching": {"prefix": ["192.168.1.0/24", "192.168.2.0/24"]}, "actions": {"next_term": False}},
            ]
        }
        assert source == original
        assert preview.complete is False
        assert preview.write_authorized is False
        assert "192.168.1.0" not in repr(preview)

    @pytest.mark.parametrize(
        "source",
        [
            {"terms": [{"matching": {"prefix": ["10.0.0.0/16-24"]}}]},
            {"terms": [{"matching": {"prefix": ["10.0.0.1/24"]}}]},
            {"terms": [{"matching": {"network": ["10.0.0.0/24"]}}]},
            {"terms": [{"matching": {"network": ["campus", "campus"]}}]},
            {"terms": [{"matching": {"protocol": ["unsupported"]}}]},
            {"terms": [{"matching": {"prefix": ["10.0.0.0/24"]}}, {"actions": {"community": "SECRET-MARKER"}}]},
            {"terms": [{"matching": {"route_exists": "SECRET-MARKER"}}]},
            {"terms": [{"actions": {"community": "SECRET-MARKER"}}]},
            {"terms": [{"actions": {"accept": 1}}]},
            {"terms": [{}, {}]},
            {"terms": [{"matching": {"prefix": ["10.0.0.0/16", "10.0.1.0/24"]}}]},
        ],
    )
    def test_rejects_invalid_source_before_translation(self, source: object) -> None:
        """Reject unsupported terms and overlapping sources before a translator runs."""
        calls: list[str] = []
        with pytest.raises(GatewayPolicyError) as error:
            GatewayPolicyPlanner.preview(source, lambda prefix: calls.append(prefix) or prefix)
        assert calls == []
        assert "SECRET-MARKER" not in str(error.value)

    @pytest.mark.parametrize("destination", ["10.0.1.0/24", "192.168.0.0/16", "2001:db8::/64", "invalid"])
    def test_rejects_invalid_destination(self, destination: str) -> None:
        """Reject an overlapping, resized, cross-family, or malformed destination."""
        source = {"terms": [{"matching": {"prefix": ["10.0.1.0/24"]}}]}
        with pytest.raises(GatewayPolicyError):
            GatewayPolicyPlanner.preview(source, lambda _: destination)

    def test_rejects_colliding_destination_prefixes(self) -> None:
        """Reject separate source prefixes that map to the same destination."""
        source = {"terms": [{"matching": {"prefix": ["10.0.1.0/24", "10.0.2.0/24"]}}]}
        with pytest.raises(GatewayPolicyError, match="destination prefixes overlap"):
            GatewayPolicyPlanner.preview(source, lambda _: "192.168.1.0/24")

    def test_translates_ipv6_prefix(self) -> None:
        """Preserve the IPv6 subnet size during translation."""
        source = {"terms": [{"matching": {"prefix": ["2001:db8:1::/64"]}}]}
        mapping = AddressTranslation("2001:db8:1::/64", "2001:db8:2::/64")
        preview = GatewayPolicyPlanner.preview(source, mapping.translate_subnet)
        assert preview.configuration == {"terms": [{"matching": {"prefix": ["2001:db8:2::/64"]}}]}

    def test_discards_translation_error_details(self) -> None:
        """Do not include the translation provider error in the reported failure."""
        source = {"terms": [{"matching": {"prefix": ["10.0.1.0/24"]}}]}

        def fail(_: str) -> str:
            """Simulate a translation failure that contains private information."""
            raise ValueError("SECRET-MARKER")

        with pytest.raises(GatewayPolicyError) as error:
            GatewayPolicyPlanner.preview(source, fail)
        assert "SECRET-MARKER" not in str(error.value)
