"""Verify the read-only gateway BGP preview for via=lan and its rejection paths."""

from copy import deepcopy

import pytest

from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.routing.gateway.errors import GatewayBgpError
from src.interfaces.campus_clone.planning.routing.gateway.planner import GatewayBgpPlanner


def _lan_source(**overrides: object) -> dict[str, object]:
    """Build a valid via=lan gateway source and apply the test-specific overrides."""
    source: dict[str, object] = {
        "via": "lan",
        "type": "external",
        "local_as": 65000,
        "neighbors": {"10.0.0.1": {"neighbor_as": 65001}},
    }  # Hold the smallest valid via=lan configuration
    source.update(overrides)  # Apply the field under test
    return source


class TestGatewayBgpPreview:
    """Check that the preview keeps explicit settings without authorizing writes."""

    def test_translates_neighbors_and_preserves_explicit_settings(self) -> None:
        """Keep BFD, timers, policies, and flags while translating each neighbor address."""
        source = _lan_source(
            bfd_minimum_interval=350,
            bfd_multiplier=5,
            hold_time=120,
            graceful_restart_time=30,
            import_policy="import_routes",
            export="export_all",
            networks=["campus"],
            no_private_as=True,
            neighbors={"10.0.0.1": {"neighbor_as": 65001, "export_policy": "export_routes", "multihop_ttl": 0}},
        )
        mapping = AddressTranslation("10.0.0.0/24", "192.0.2.0/24")
        preview = GatewayBgpPlanner().preview(source, mapping.translate_address)
        assert preview.configuration == {
            **{key: value for key, value in source.items() if key != "neighbors"},
            "neighbors": {"192.0.2.1": {"neighbor_as": 65001, "export_policy": "export_routes", "multihop_ttl": 0}},
        }
        assert source["neighbors"] == {
            "10.0.0.1": {"neighbor_as": 65001, "export_policy": "export_routes", "multihop_ttl": 0}
        }
        assert preview.complete is False
        assert preview.write_authorized is False
        assert "192.0.2.1" not in repr(preview)

    def test_preserves_explicit_disable_bfd_without_adding_bfd_values(self) -> None:
        """Keep disable_bfd as given and add no BFD interval or multiplier default."""
        source = _lan_source(disable_bfd=True)
        preview = GatewayBgpPlanner().preview(source, lambda _: "192.0.2.1")
        assert preview.configuration["disable_bfd"] is True
        assert "bfd_minimum_interval" not in preview.configuration
        assert "bfd_multiplier" not in preview.configuration
        assert "hold_time" not in preview.configuration

    def test_preserves_null_bfd_values_and_neighbor_flags(self) -> None:
        """Keep an explicit null BFD value and a disabled neighbor flag as given."""
        source = _lan_source(
            bfd_minimum_interval=None,
            bfd_multiplier=None,
            neighbors={"10.0.0.1": {"neighbor_as": 65001, "disabled": True}},
        )
        preview = GatewayBgpPlanner().preview(source, lambda _: "192.0.2.1")
        assert preview.configuration["bfd_minimum_interval"] is None
        assert preview.configuration["neighbors"] == {"192.0.2.1": {"neighbor_as": 65001, "disabled": True}}

    def test_translates_ipv6_neighbor_within_its_family(self) -> None:
        """Keep the address family and host offset for an IPv6 neighbor."""
        mapping = AddressTranslation("2001:db8:1::/64", "2001:db8:2::/64")
        source = _lan_source(type="internal", local_as=1, neighbors={"2001:db8:1::2": {"neighbor_as": 1}})
        preview = GatewayBgpPlanner().preview(source, mapping.translate_address)
        assert preview.configuration["neighbors"] == {"2001:db8:2::2": {"neighbor_as": 1}}

    def test_accepts_schema_boundary_values(self) -> None:
        """Accept the documented minimum and maximum values for each numeric field."""
        source = _lan_source(
            local_as=4294967295,
            bfd_minimum_interval=255000,
            bfd_multiplier=255,
            hold_time=0,
            graceful_restart_time=4095,
            neighbors={"10.0.0.1": {"neighbor_as": 4294967294, "hold_time": 65535, "multihop_ttl": 255}},
        )
        preview = GatewayBgpPlanner().preview(source, lambda _: "192.0.2.1")
        assert preview.configuration["local_as"] == 4294967295
        assert preview.configuration["graceful_restart_time"] == 4095


class TestGatewayBgpRejection:
    """Reject incomplete translations and inputs outside the supported via=lan subset."""

    @pytest.mark.parametrize(
        "source",
        [
            _lan_source(auth_key="SECRET-MARKER"),
            _lan_source(unknown="SECRET-MARKER"),
            _lan_source(via="tunnel"),
            _lan_source(via="wan"),
            _lan_source(tunnel_name="SECRET-MARKER"),
            _lan_source(vpn_name="SECRET-MARKER"),
            _lan_source(wan_name="SECRET-MARKER"),
            {key: value for key, value in _lan_source().items() if key != "via"},
            {key: value for key, value in _lan_source().items() if key != "local_as"},
            {key: value for key, value in _lan_source().items() if key != "neighbors"},
            _lan_source(neighbors={}),
            _lan_source(local_as=True),
            _lan_source(local_as=4294967296),
            _lan_source(local_as="{{local_as}}"),
            _lan_source(local_as="65000"),
            _lan_source(hold_time=2.0),
            _lan_source(hold_time=65536),
            _lan_source(graceful_restart_time=4096),
            _lan_source(bfd_minimum_interval=0),
            _lan_source(bfd_minimum_interval=255001),
            _lan_source(bfd_multiplier=0),
            _lan_source(bfd_multiplier=256),
            _lan_source(disable_bfd="yes"),
            _lan_source(disable_bfd=True, bfd_minimum_interval=350),
            _lan_source(disable_bfd=True, bfd_multiplier=3),
            _lan_source(networks=["", "campus"]),
            _lan_source(networks=["campus", 1]),
            _lan_source(networks=["{{network}}"]),
            _lan_source(import_policy="{{policy}}"),
            _lan_source(export=" padded "),
            _lan_source(type="both"),
            _lan_source(neighbors={"10.0.0.1": {"neighbor_as": 65001, "tunnel_via": "primary"}}),
            _lan_source(neighbors={"10.0.0.1": {"neighbor_as": 65001, "unknown": "SECRET-MARKER"}}),
            _lan_source(neighbors={"10.0.0.1": {"neighbor_as": "{{peer_as}}"}}),
            _lan_source(neighbors={"10.0.0.1": {"neighbor_as": 65001, "multihop_ttl": 256}}),
            _lan_source(neighbors={"10.0.0.1": {"neighbor_as": 65001, "disabled": "true"}}),
            _lan_source(neighbors={"10.0.0.1": {"neighbor_as": 65001}, "fe80::1%12": {"neighbor_as": 1}}),
            _lan_source(type="internal", neighbors={"10.0.0.1": {"neighbor_as": 65001}}),
            _lan_source(type="external", neighbors={"10.0.0.1": {"neighbor_as": 65000}}),
        ],
    )
    def test_rejects_unsupported_or_invalid_fields(self, source: object) -> None:
        """Reject each invalid field before any address translation begins."""
        calls: list[str] = []
        with pytest.raises(GatewayBgpError) as error:
            GatewayBgpPlanner().preview(source, lambda address: calls.append(address) or address)
        assert calls == []
        assert "SECRET-MARKER" not in str(error.value)

    @pytest.mark.parametrize("destination", ["10.0.0.1", "2001:db8::1", "bad-address", "fe80::1%12", "10.0.0.01"])
    def test_rejects_invalid_neighbor_translation(self, destination: str) -> None:
        """Reject unchanged, cross-family, malformed, scoped, and non-canonical destinations."""
        with pytest.raises(GatewayBgpError):
            GatewayBgpPlanner().preview(_lan_source(), lambda _: destination)

    @pytest.mark.parametrize(
        "networks",
        [["10.0.0.0/24"], ["2001:db8::/64"], ["campus", "192.0.2.0/24"], ["10.0.0.1"], ["2001:db8::1"]],
    )
    def test_rejects_ip_prefix_networks_without_translating_them(self, networks: list[str]) -> None:
        """Reject IP prefixes and addresses in networks so an unchanged prefix is never presented as translated."""
        calls: list[str] = []
        source = _lan_source(networks=networks)
        with pytest.raises(GatewayBgpError):
            GatewayBgpPlanner().preview(source, lambda address: calls.append(address) or address)
        assert calls == []

    def test_rejects_duplicate_destination_neighbors(self) -> None:
        """Do not merge two source neighbors into one destination."""
        source = _lan_source(neighbors={"10.0.0.1": {"neighbor_as": 1}, "10.0.0.2": {"neighbor_as": 2}})
        with pytest.raises(GatewayBgpError):
            GatewayBgpPlanner().preview(source, lambda _: "192.0.2.1")

    def test_rejects_a_destination_that_is_another_source(self) -> None:
        """Do not place a translated neighbor on an original neighbor address."""
        source = _lan_source(neighbors={"10.0.0.1": {"neighbor_as": 1}, "10.0.0.2": {"neighbor_as": 2}})
        with pytest.raises(GatewayBgpError):
            GatewayBgpPlanner().preview(source, lambda _: "10.0.0.2")

    def test_rejects_translation_failure_without_disclosing_the_error(self) -> None:
        """Hide provider error text and keep no exception context from the failure."""
        source = _lan_source()

        def fail(_: str) -> str:
            """Raise a provider error that contains a secret marker."""
            raise ValueError("SECRET-MARKER")

        with pytest.raises(GatewayBgpError) as error:
            GatewayBgpPlanner().preview(source, fail)
        assert "SECRET-MARKER" not in str(error.value)
        assert error.value.__cause__ is None
        assert error.value.__context__ is None

    def test_leaves_the_source_unchanged_after_a_rejection(self) -> None:
        """Keep the caller's source mapping identical when the preview is rejected."""
        source = _lan_source(neighbors={"10.0.0.1": {"neighbor_as": 1}, "10.0.0.2": {"neighbor_as": 2}})
        original = deepcopy(source)
        with pytest.raises(GatewayBgpError):
            GatewayBgpPlanner().preview(source, lambda _: "192.0.2.1")
        assert source == original
