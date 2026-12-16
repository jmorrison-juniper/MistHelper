"""Verify that read-only site, device, and EVPN discovery can share verified scope."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from mistapi import APISession
from mistapi.api.v1.sites import sites

from src.interfaces.campus_clone.discovery.evpn.factory import EvpnDiscoveryFactory
from src.interfaces.campus_clone.discovery.evpn.schemas.records.scope import EvpnSiteOwnership, EvpnTopologyScope
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.inputs import DeviceInventoryBounds
from src.interfaces.campus_clone.discovery.site.devices.wiring import build_site_device_inventory
from src.interfaces.campus_clone.discovery.site.site_ownership import SiteOwnershipError, SiteOwnershipVerifier

ORG_ID = "11111111-2222-4333-8444-555555555555"
OTHER_ORG_ID = "99999999-2222-4333-8444-555555555555"
SITE_ID = "77777777-2222-4333-8444-555555555555"
TOPOLOGY_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
DEVICE_ID = "11111111-1111-4111-8111-111111111111"


def response(data: object, status: int = 200) -> SimpleNamespace:
    """Return the response fields required by the read-only discovery components."""
    headers = {"X-Page-Total": "1", "X-Page-Limit": "100", "X-Page-Page": "1"}
    return SimpleNamespace(status_code=status, data=data, headers=headers)


def test_verified_site_device_and_topology_reads_use_only_get() -> None:
    """Use one verified site for device and site-scoped EVPN reads."""
    session = Mock(spec=APISession)
    topology = {"id": TOPOLOGY_ID, "org_id": ORG_ID, "site_id": SITE_ID, "for_site": True}

    def read(uri: str, query: dict[str, str]) -> SimpleNamespace:
        """Return the corresponding source record for each SDK GET."""
        if uri == f"/api/v1/sites/{SITE_ID}":
            return response({"id": SITE_ID, "org_id": ORG_ID})
        if uri == f"/api/v1/sites/{SITE_ID}/devices":
            assert query["type"] == "all"
            return response([{"id": DEVICE_ID, "site_id": SITE_ID, "type": "switch"}])
        if uri == f"/api/v1/orgs/{ORG_ID}/evpn_topologies":
            return response([topology])
        if uri == f"/api/v1/sites/{SITE_ID}/evpn_topologies/{TOPOLOGY_ID}":
            return response({**topology, "switches": [{"mac": "5c5b35000003", "role": "core"}]})
        raise AssertionError("Unexpected SDK request")

    session.mist_get.side_effect = read
    verified = SiteOwnershipVerifier(lambda site_id: sites.getSiteInfo(session, site_id)).verify(SITE_ID, ORG_ID)
    devices = build_site_device_inventory().discover(session, verified.site_id, DeviceInventoryBounds())
    discovery = EvpnDiscoveryFactory.build_read_only()
    listing = discovery.discover(session, verified.org_id)
    scope = EvpnTopologyScope.from_summary(listing.topologies[0], verified.org_id)
    detail = discovery.read_detail(session, scope, EvpnSiteOwnership(verified.site_id, verified.org_id))

    assert [device.device_id for device in devices.devices] == [DEVICE_ID]
    assert detail.topology_id == TOPOLOGY_ID
    assert detail.site_id == verified.site_id
    assert listing.complete is False
    assert [call[0] for call in session.method_calls] == ["mist_get"] * 4
    assert [call.kwargs["uri"] for call in session.mist_get.call_args_list] == [
        f"/api/v1/sites/{SITE_ID}",
        f"/api/v1/sites/{SITE_ID}/devices",
        f"/api/v1/orgs/{ORG_ID}/evpn_topologies",
        f"/api/v1/sites/{SITE_ID}/evpn_topologies/{TOPOLOGY_ID}",
    ]


def test_foreign_site_stops_before_device_and_topology_reads() -> None:
    """Reject a site from another organization before reading dependent records."""
    session = Mock(spec=APISession)
    session.mist_get.return_value = response({"id": SITE_ID, "org_id": OTHER_ORG_ID})
    verifier = SiteOwnershipVerifier(lambda site_id: sites.getSiteInfo(session, site_id))
    with pytest.raises(SiteOwnershipError, match="does not match"):
        verifier.verify(SITE_ID, ORG_ID)
    assert [call[0] for call in session.method_calls] == ["mist_get"]


@pytest.mark.parametrize("status", [403, 503])
def test_device_failure_stops_before_topology_reads(status: int) -> None:
    """A denied or failed device read does not trigger an EVPN read."""
    session = Mock(spec=APISession)
    session.mist_get.side_effect = [
        response({"id": SITE_ID, "org_id": ORG_ID}),
        response({"error": "private response"}, status),
    ]
    verified = SiteOwnershipVerifier(lambda site_id: sites.getSiteInfo(session, site_id)).verify(SITE_ID, ORG_ID)
    with pytest.raises(SiteDeviceInventoryError) as error:
        build_site_device_inventory().discover(session, verified.site_id, DeviceInventoryBounds())
    assert "private response" not in str(error.value)
    assert [call[0] for call in session.method_calls] == ["mist_get", "mist_get"]
