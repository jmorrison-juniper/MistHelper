"""Verify the read-only switch BGP preview and its rejection paths."""

import pytest

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.routing.switch_bgp import SwitchBgpError, SwitchBgpPlanner


class TestSwitchBgpPreview:
    """Check that the preview retains routing settings without authorizing writes."""

    def test_translates_neighbors_and_preserves_settings(self) -> None:
        """Keep policy, timers, and AS values while translating each neighbor."""
        source = {
            "type": "external",
            "local_as": 65000,
            "bfd_minimum_interval": 350,
            "hold_time": 90,
            "import_policy": "import_routes",
            "networks": ["campus"],
            "neighbors": {"10.0.0.1": {"neighbor_as": 65001, "export_policy": "export_routes"}},
        }
        mapping = AddressTranslation("10.0.0.0/24", "192.0.2.0/24")
        preview = SwitchBgpPlanner().preview(source, mapping.translate_address)
        assert preview.configuration == {
            "type": "external",
            "local_as": 65000,
            "bfd_minimum_interval": 350,
            "hold_time": 90,
            "import_policy": "import_routes",
            "networks": ["campus"],
            "neighbors": {"192.0.2.1": {"neighbor_as": 65001, "export_policy": "export_routes"}},
        }
        assert source["neighbors"] == {"10.0.0.1": {"neighbor_as": 65001, "export_policy": "export_routes"}}
        assert preview.complete is False
        assert preview.write_authorized is False
        assert "192.0.2.1" not in repr(preview)

    def test_translates_ipv6_neighbor(self) -> None:
        """Keep the address family and host offset for an IPv6 neighbor."""
        mapping = AddressTranslation("2001:db8:1::/64", "2001:db8:2::/64")
        source = {"type": "internal", "local_as": 1, "neighbors": {"2001:db8:1::2": {"neighbor_as": 1}}}
        preview = SwitchBgpPlanner().preview(source, mapping.translate_address)
        assert preview.configuration["neighbors"] == {"2001:db8:2::2": {"neighbor_as": 1}}

    def test_preserves_valid_boundary_values_without_adding_defaults(self) -> None:
        """Retain the explicit Mist schema boundaries in an empty-neighbor preview."""
        source = {"type": "external", "local_as": 4294967294, "bfd_minimum_interval": 255000, "hold_time": 0}
        preview = SwitchBgpPlanner().preview(source, lambda _: "192.0.2.1")
        assert preview.configuration == source


class TestSwitchBgpRejection:
    """Reject incomplete translations and inputs outside the supported subset."""

    @pytest.mark.parametrize(
        "source",
        [
            {"type": "external", "local_as": 65000, "auth_key": "SECRET-MARKER"},
            {"type": "external", "local_as": 65000, "unknown": "SECRET-MARKER"},
            {"type": "external", "local_as": True},
            {"type": "external", "local_as": 4294967295},
            {"type": "external", "local_as": "{{variable}}"},
            {"type": "external", "local_as": 65000, "hold_time": 2},
            {"type": "external", "local_as": 65000, "bfd_minimum_interval": 0},
            {"type": "external", "local_as": 65000, "bfd_minimum_interval": 255001},
            {"type": "external", "local_as": 65000, "networks": ["", "campus"]},
            {"type": "external", "local_as": 65000, "networks": ["campus", 1]},
            {"type": "external", "local_as": 65000, "networks": ["{{network}}"]},
            {"type": "external", "local_as": 65000, "import_policy": "{{policy}}"},
            {"type": "external", "local_as": 65000, "neighbors": {"10.0.0.1": {"neighbor_as": 65000}}},
            {"type": "internal", "local_as": 65000, "neighbors": {"10.0.0.1": {"neighbor_as": 65001}}},
            {"type": "external", "local_as": 65000, "neighbors": {"10.0.0.1": {"unknown": "SECRET-MARKER"}}},
            {"type": "external", "local_as": 65000, "neighbors": {"fe80::1%12": {"neighbor_as": 1}}},
        ],
    )
    def test_rejects_unsupported_or_invalid_fields(self, source: object) -> None:
        """Do not translate any field when the input is invalid."""
        calls: list[str] = []
        with pytest.raises(SwitchBgpError) as error:
            SwitchBgpPlanner().preview(source, lambda address: calls.append(address) or address)
        assert calls == []
        assert "SECRET-MARKER" not in str(error.value)

    @pytest.mark.parametrize("destination", ["10.0.0.1", "2001:db8::1", "bad-address", "fe80::1%12"])
    def test_rejects_invalid_neighbor_translation(self, destination: str) -> None:
        """Reject unchanged, cross-family, malformed, and scoped destinations."""
        source = {"type": "external", "local_as": 65000, "neighbors": {"10.0.0.1": {"neighbor_as": 65001}}}
        with pytest.raises(SwitchBgpError):
            SwitchBgpPlanner().preview(source, lambda _: destination)

    def test_rejects_duplicate_destination_neighbors(self) -> None:
        """Do not merge two source neighbors into one destination."""
        source = {
            "type": "external",
            "local_as": 65000,
            "neighbors": {"10.0.0.1": {"neighbor_as": 1}, "10.0.0.2": {"neighbor_as": 2}},
        }
        with pytest.raises(SwitchBgpError):
            SwitchBgpPlanner().preview(source, lambda _: "192.0.2.1")

    def test_rejects_a_destination_that_is_another_source(self) -> None:
        """Do not place a translated neighbor on an original neighbor address."""
        source = {
            "type": "external",
            "local_as": 65000,
            "neighbors": {"10.0.0.1": {"neighbor_as": 1}, "10.0.0.2": {"neighbor_as": 2}},
        }
        with pytest.raises(SwitchBgpError):
            SwitchBgpPlanner().preview(source, lambda _: "10.0.0.2")

    def test_rejects_translation_failure_without_disclosing_the_error(self) -> None:
        """Hide provider error details because they can contain sensitive data."""
        source = {"type": "external", "local_as": 65000, "neighbors": {"10.0.0.1": {"neighbor_as": 1}}}

        def fail(_: str) -> str:
            raise ValueError("SECRET-MARKER")

        with pytest.raises(SwitchBgpError) as error:
            SwitchBgpPlanner().preview(source, fail)
        assert "SECRET-MARKER" not in str(error.value)
        assert error.value.__cause__ is None
        assert error.value.__context__ is None

    def test_invalid_address_does_not_retain_private_exception_context(self) -> None:
        """Do not keep parser exceptions that contain source configuration."""
        source = {"type": "external", "local_as": 65000, "neighbors": {"SECRET-MARKER": {"neighbor_as": 1}}}
        with pytest.raises(SwitchBgpError) as error:
            SwitchBgpPlanner().preview(source, lambda _: "192.0.2.1")
        assert "SECRET-MARKER" not in str(error.value)
        assert error.value.__context__ is None
