"""Check compatible read-only fabric previews against one address mapping."""

import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.interfaces.campus_clone.discovery.evpn.factory import EvpnDiscoveryFactory
from src.interfaces.campus_clone.discovery.evpn.schemas.records.scope import EvpnTopologyScope
from src.interfaces.campus_clone.domain.addressing.address_translation import AddressTranslation
from src.interfaces.campus_clone.planning.composition import NetworkDependencyComposition
from src.interfaces.campus_clone.planning.evpn_options import EvpnOptionsPlanner
from src.interfaces.campus_clone.planning.routing.gateway.planner import GatewayBgpPlanner
from src.interfaces.campus_clone.planning.routing.network import NetworkPreviewPlanner
from src.interfaces.campus_clone.planning.routing.switch_bgp import SwitchBgpError, SwitchBgpPlanner


def test_discovered_topology_options_feed_the_incomplete_preview() -> None:
    """Translate supported options from the validated topology response without writes."""
    org_id = "11111111-2222-4333-8444-555555555555"
    topology_id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    source = {"underlay": {"subnet": "10.10.0.0/24"}, "vs_instances": {"guest": {"networks": ["guest"]}}}
    response = SimpleNamespace(
        status_code=200,
        data={"id": topology_id, "org_id": org_id, "switches": [], "evpn_options": source},
    )
    read = Mock(return_value=response)
    discovery = EvpnDiscoveryFactory.build(Mock(), read, Mock())
    detail = discovery.read_detail(object(), EvpnTopologyScope(org_id, topology_id, False, None))
    assert detail.options.status == "available"
    assert detail.options.configuration == (
        b'{"underlay":{"subnet":"10.10.0.0/24"},"vs_instances":{"guest":{"networks":["guest"]}}}'
    )
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    preview = EvpnOptionsPlanner().preview(json.loads(detail.options.configuration), mapping.translate_subnet)
    assert preview.options == {
        "underlay": {"subnet": "192.0.2.0/24"},
        "vs_instances": {"guest": {"networks": ["guest"]}},
    }
    assert preview.complete is False
    assert read.call_count == 1

    dependencies = NetworkDependencyComposition.preview(
        json.loads(detail.options.configuration),
        (
            {"name": "guest", "routed_for_networks": ["campus"]},
            {"name": "campus", "routed_for_networks": ["guest", "services"]},
        ),
    )
    assert dependencies.networks == ("guest", "campus")
    assert dependencies.missing == ("services",)
    assert dependencies.edges == (("guest", "campus"), ("campus", "guest"), ("campus", "services"))
    assert dependencies.complete is False
    assert dependencies.write_authorized is False


def test_fabric_previews_keep_two_switch_peers_and_policy_names() -> None:
    """Translate a shared underlay and retain both peer relationships without authorizing writes."""
    fabric = {
        "underlay": {"subnet": "10.10.0.0/24", "as_base": 65000},
        "vs_instances": {"guest": {"networks": ["guest"]}},
    }
    switches = (
        {
            "type": "external",
            "local_as": 65001,
            "bfd_minimum_interval": 350,
            "import_policy": "campus_in",
            "neighbors": {"10.10.0.2": {"neighbor_as": 65002, "export_policy": "campus_out"}},
        },
        {
            "type": "external",
            "local_as": 65002,
            "bfd_minimum_interval": 350,
            "import_policy": "campus_in",
            "neighbors": {"10.10.0.1": {"neighbor_as": 65001, "export_policy": "campus_out"}},
        },
    )
    original = deepcopy((fabric, switches))
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    fabric_preview = EvpnOptionsPlanner().preview(fabric, mapping.translate_subnet)
    switch_previews = tuple(SwitchBgpPlanner().preview(item, mapping.translate_address) for item in switches)

    assert fabric_preview.options == {
        "underlay": {"subnet": "192.0.2.0/24", "as_base": 65000},
        "vs_instances": {"guest": {"networks": ["guest"]}},
    }
    assert switch_previews[0].configuration == {
        **switches[0],
        "neighbors": {"192.0.2.2": {"neighbor_as": 65002, "export_policy": "campus_out"}},
    }
    assert switch_previews[1].configuration == {
        **switches[1],
        "neighbors": {"192.0.2.1": {"neighbor_as": 65001, "export_policy": "campus_out"}},
    }
    assert (fabric, switches) == original
    assert fabric_preview.complete is False
    assert all(not preview.complete and not preview.write_authorized for preview in switch_previews)


def test_network_gateway_and_bgp_neighbor_use_the_same_mapping() -> None:
    """Keep the gateway and BGP peer relationship in the read-only previews."""
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    network = {"name": "handoff", "subnet": "10.10.0.0/24", "gateway": "10.10.0.1"}
    bgp = {"type": "external", "local_as": 65001, "neighbors": {"10.10.0.1": {"neighbor_as": 65002}}}
    network_preview = NetworkPreviewPlanner().preview(network, mapping.translate_subnet, mapping.translate_address)
    bgp_preview = SwitchBgpPlanner().preview(bgp, mapping.translate_address)
    assert network_preview.network["subnet"] == "192.0.2.0/24"
    assert network_preview.network["gateway"] == "192.0.2.1"
    assert bgp_preview.configuration["neighbors"] == {"192.0.2.1": {"neighbor_as": 65002}}
    assert network_preview.complete is False
    assert network_preview.write_authorized is False
    assert bgp_preview.complete is False
    assert bgp_preview.write_authorized is False


def test_dual_gateway_previews_keep_peer_and_policy_relationships() -> None:
    """Translate both gateway peers and preserve their BFD and policy settings."""
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    gateways = (
        {
            "via": "lan",
            "type": "external",
            "local_as": 65001,
            "bfd_minimum_interval": 350,
            "import_policy": "campus_in",
            "neighbors": {"10.10.0.2": {"neighbor_as": 65002, "export_policy": "campus_out"}},
        },
        {
            "via": "lan",
            "type": "external",
            "local_as": 65002,
            "bfd_minimum_interval": 350,
            "import_policy": "campus_in",
            "neighbors": {"10.10.0.1": {"neighbor_as": 65001, "export_policy": "campus_out"}},
        },
    )
    original = deepcopy(gateways)
    previews = tuple(GatewayBgpPlanner().preview(gateway, mapping.translate_address) for gateway in gateways)
    assert previews[0].configuration == {
        **gateways[0],
        "neighbors": {"192.0.2.2": {"neighbor_as": 65002, "export_policy": "campus_out"}},
    }
    assert previews[1].configuration == {
        **gateways[1],
        "neighbors": {"192.0.2.1": {"neighbor_as": 65001, "export_policy": "campus_out"}},
    }
    assert gateways == original
    assert all(not preview.complete and not preview.write_authorized for preview in previews)


def test_unmapped_bgp_peer_stops_the_switch_preview() -> None:
    """Reject an incomplete mapping rather than retain the production peer."""
    mapping = AddressTranslation("10.10.0.0/24", "192.0.2.0/24")
    source = {"type": "external", "local_as": 65001, "neighbors": {"10.11.0.1": {"neighbor_as": 65002}}}
    with pytest.raises(SwitchBgpError):
        SwitchBgpPlanner().preview(source, mapping.translate_address)
