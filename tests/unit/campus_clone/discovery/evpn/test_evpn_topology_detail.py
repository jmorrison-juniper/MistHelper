"""Behavior tests for read-only EVPN topology detail reads with injected fake SDK responses."""

import json
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import Mock

import pytest
import requests

from src.interfaces.campus_clone.discovery.evpn.factory import EvpnDiscoveryFactory
from src.interfaces.campus_clone.discovery.evpn.schemas.foundation.errors import EvpnDiscoveryError
from src.interfaces.campus_clone.discovery.evpn.schemas.foundation.limits import MAX_SWITCHES
from src.interfaces.campus_clone.discovery.evpn.schemas.records.scope import EvpnTopologyScope
from src.interfaces.campus_clone.discovery.evpn.validation import TopologyDetailValidator

ORG_ID = "11111111-2222-4333-8444-555555555555"  # Organization ID that every request uses
OTHER_ORG_ID = "99999999-2222-4333-8444-555555555555"  # Organization ID that a body must not name
TOPOLOGY_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"  # Topology ID that every request names
SECRET_TEXT = "SECRET-TOKEN-VALUE-456"  # Canary text that must never reach an error message
SESSION: Any = object()  # Stand-in session, because the fake read function never uses it


def switch(mac: str = "5c5b35000003", **overrides: Any) -> dict[str, Any]:
    """Build one valid switch member with keyword overrides for the case under test."""
    member: dict[str, Any] = {"mac": mac, "role": "core", "pod": 1, "uplinks": ["5c5b35000001"]}
    member.update(overrides)  # Apply the case-specific fields
    return member


def topology_body(switches: Any = None, **overrides: Any) -> dict[str, Any]:
    """Build one valid topology body. A None switch list uses one default switch."""
    body: dict[str, Any] = {
        "id": TOPOLOGY_ID,  # Identifier that matches the request
        "org_id": ORG_ID,  # Organization that matches the request
        "name": "CC",  # Printable display name
        "switches": [switch()] if switches is None else switches,  # Default to one switch member
        "config": {"secret": SECRET_TEXT},  # Switch config that must never be copied into a record
    }
    body.update(overrides)  # Apply the case-specific fields
    return body


@dataclass
class FakeResponse:
    """Stand-in for the SDK response with the attributes that the validator reads."""

    status_code: Any = 200  # HTTP status that the fake response reports
    data: Any = field(default_factory=dict)  # Body that the fake response reports


class FakeGetFunction:
    """Read function fake that returns one scripted response or raises one scripted exception."""

    def __init__(self, scripted: Any) -> None:
        """Store the scripted response or exception."""
        self._scripted = scripted  # Response or exception that every call returns or raises
        self.calls: list[tuple[str, str]] = []  # Positional org and topology identifiers of each call

    def __call__(self, mist_session: Any, org_id: str, evpn_topology_id: str) -> Any:
        """Record the positional arguments and return or raise the scripted value."""
        self.calls.append((org_id, evpn_topology_id))  # Keep the call for the assertions
        if isinstance(self._scripted, Exception):  # A scripted failure is raised as the SDK would raise it
            raise self._scripted
        return self._scripted


def read(scripted: Any, topology_id: str = TOPOLOGY_ID) -> tuple[Any, FakeGetFunction]:
    """Run one organization-scoped detail read through the fake function and return the result with the fake."""
    fake_get = FakeGetFunction(scripted)  # Scripted response with call recording
    discovery = EvpnDiscoveryFactory.build(_forbidden_list, fake_get, _forbidden_site_get)  # Inject the reads
    scope = EvpnTopologyScope(org_id=ORG_ID, topology_id=topology_id, for_site=False, site_id=None)  # Org scope
    return discovery.read_detail(SESSION, scope), fake_get


def _forbidden_list(mist_session: Any, org_id: str, **kwargs: Any) -> Any:
    """Fail the test when a detail read calls the list function."""
    raise AssertionError("detail read must not call the list function")


def _forbidden_site_get(mist_session: Any, site_id: str, evpn_topology_id: str) -> Any:
    """Fail the test when an organization-scoped read calls the site detail function."""
    raise AssertionError("organization-scoped read must not call the site detail function")


class TestDetailHappyPath:
    """A valid body becomes one record with normalized MAC addresses and no switch configuration."""

    def test_port_override_identity(self) -> None:
        """Detect private changes without storing descriptions in the role or address evidence."""
        port = {"usage": "evpn_uplink", "description": SECRET_TEXT}
        body = topology_body([switch(config={"port_config": {"xe-0/0/1": port}})])
        first = read(FakeResponse(data=body))[0].settings.overrides[0]
        assert first.ports.records == (("xe-0/0/1", "evpn_uplink", None, None),)
        assert SECRET_TEXT.encode() not in first.evidence and SECRET_TEXT not in repr(first.ports)
        port["description"] = "changed"
        second = read(FakeResponse(data=body))[0].settings.overrides[0]
        assert first.ports == second.ports and first.port_fingerprint != second.port_fingerprint
        assert first != second

    def test_pod_names_remain_private_and_immutable(self) -> None:
        """Keep omission, an empty map, and numbered labels distinct."""
        labels = {"3": "Distribution", "1": "Building A"}
        detail, _ = read(FakeResponse(data=topology_body(pod_names=labels)))
        labels.clear()
        assert detail.settings.pod_names == (("1", "Building A"), ("3", "Distribution"))
        assert "Building A" not in repr(detail)
        assert read(FakeResponse(data=topology_body(pod_names={})))[0].settings.pod_names == ()
        assert read(FakeResponse(data=topology_body()))[0].settings.pod_names is None

    @pytest.mark.parametrize("labels", [None, [], {"1": ""}, {"1": False}, {"01": "A"}, {"256": "A"}, {"1": "a\nb"}])
    def test_invalid_pod_names(self, labels: object) -> None:
        """Refuse ambiguous pod numbers and unsafe labels without displaying the input."""
        with pytest.raises(EvpnDiscoveryError, match="pod"):
            read(FakeResponse(data=topology_body(pod_names=labels)))

    @pytest.mark.parametrize("address", ["2001:db8::17", "2001:db8:1::17"])
    def test_override_mask_requires_local_network(self, address: str) -> None:
        """Bind a missing mask to the same local subnet without copying any port data."""
        interface = {"type6": "static", "ip6": address}
        settings = {
            "other_ip_configs": {"users": interface},
            "networks": {"users": {"vlan_id": 40, "subnet6": "2001:db8::/64"}},
            "port_config": {"private": SECRET_TEXT},
        }
        detail, _ = read(FakeResponse(data=topology_body([switch(config=settings)])))
        interface.clear()
        override = detail.settings.overrides[0]
        assert SECRET_TEXT.encode() not in override.evidence and address not in repr(detail)
        if address == "2001:db8::17":
            assert override.protected_prefixes() == {"2001:db8::/64"}
        else:
            with pytest.raises(ValueError, match="differs from its network"):
                override.protected_prefixes()

    @pytest.mark.parametrize(
        "config",
        [None, {"error": "partial"}, {"networks": []}, {"other_ip_configs": {"users": {"ip": []}}}],
    )
    def test_malformed_override(self, config: object) -> None:
        """Refuse malformed private evidence even on an unmatched member."""
        with pytest.raises(ValueError, match="override"):
            read(FakeResponse(data=topology_body([switch(config=config)])))

    def test_member_addresses_stay_private(self) -> None:
        """Preserve host offsets for drift checks even when two addresses share a subnet."""
        addresses = ["192.0.2.13/31", "2001:db8::2", "198.51.100.1"]
        member = switch(router_id="192.0.2.1", downlink_ips=addresses)
        detail, _ = read(FakeResponse(data=topology_body([member])))
        addresses.clear()
        assert detail.switches[0].addresses.downlink_ips == ("192.0.2.13/31", "2001:db8::2", "198.51.100.1")
        assert detail.switches[0].addresses.router_id == "192.0.2.1"
        assert "192.0.2." not in repr(detail) and "2001:db8:" not in repr(detail)

    @pytest.mark.parametrize(
        "fields",
        [
            {"router_id": None},
            {"router_id": "192.0.2.1/32"},
            {"router_id": "2001:db8::1"},
            {"downlink_ips": None},
            {"downlink_ips": "192.0.2.1"},
            {"downlink_ips": [True]},
            {"downlink_ips": ["192.0.2.1", SECRET_TEXT]},
            {"downlink_ips": ["fe80::1%eth0"]},
            {"downlink_ips": ["192.0.2.1/33"]},
            {"downlink_ips": ["192.0.2.1"] * (MAX_SWITCHES + 1)},
        ],
    )
    def test_invalid_member_addresses(self, fields: dict[str, object]) -> None:
        """Do not lose an exclusion or expose its input when any member field is invalid."""
        with pytest.raises(EvpnDiscoveryError) as caught:
            read(FakeResponse(data=topology_body([switch(**fields)])))
        assert SECRET_TEXT not in str(caught.value) and "address" in str(caught.value)

    def test_switch_members_are_normalized_and_config_is_not_copied(self) -> None:
        """MAC text loses separators and case, and the switch config never enters the record."""
        body = topology_body([switch(mac="5C:5B:35:00:00:03", role="border", evpn_id=4)])  # Colon form, uppercase
        detail, fake_get = read(FakeResponse(data=body))  # Read the topology once

        assert fake_get.calls == [(ORG_ID, TOPOLOGY_ID)]  # One positional call with the org and topology
        assert detail.topology_id == TOPOLOGY_ID  # Identifier that matched the request
        assert detail.name == "CC"  # Printable name is kept
        assert detail.switches[0].mac == "5c5b35000003"  # Normalized lowercase without separators
        assert detail.switches[0].role == "border"  # Role from the enum
        assert detail.switches[0].evpn_id == 4  # Identifier number is kept
        assert not hasattr(detail.switches[0], "config")  # The switch record has no configuration field
        assert SECRET_TEXT not in repr(detail)  # The canary text never reaches the record

    def test_absent_optional_lists_stay_none_not_empty(self) -> None:
        """A switch without uplink, downlink, or ESI-LAG lists records None, which is not an empty list."""
        body = topology_body([{"mac": "5c5b35000004", "role": "access"}])  # Only the required fields
        detail, _ = read(FakeResponse(data=body))  # Read the topology

        member = detail.switches[0]  # The only switch member
        assert member.links.uplinks is None
        assert member.links.downlinks is None
        assert member.links.esilag is None
        assert member.addresses.router_id is None and member.addresses.downlink_ips is None
        assert member.pod is None  # The absent pod stays None

    def test_not_proven_names_the_limits_of_one_read(self) -> None:
        """The detail record names the claims that one read cannot prove."""
        detail, _ = read(FakeResponse(data=topology_body()))  # Read one valid topology
        assert "consistent snapshot with the list" in detail.not_proven  # The snapshot claim is named
        assert "configuration safety" in detail.not_proven  # The safety claim is named

    def test_supported_options_are_copied_without_exposing_them_in_repr(self) -> None:
        """Retain supported options for a later preview without sharing the response object."""
        options = {"underlay": {"subnet": "10.1.0.0/24"}, "vs_instances": {"guest": {"networks": ["guest"]}}}
        detail, _ = read(FakeResponse(data=topology_body(evpn_options=options)))
        options["vs_instances"]["guest"]["networks"].append("new")
        assert detail.options.status == "available"
        assert json.loads(detail.options.configuration) == {
            "underlay": {"subnet": "10.1.0.0/24"},
            "vs_instances": {"guest": {"networks": ["guest"]}},
        }
        assert "10.1.0.0/24" not in repr(detail)

    @pytest.mark.parametrize("options", [None, {"unknown": SECRET_TEXT}, {"vs_instances": {"guest": {"bad": 1}}}])
    def test_unsupported_options_do_not_discard_switch_members(self, options: object) -> None:
        """Mark unsupported options without copying them or discarding valid members."""
        detail, _ = read(FakeResponse(data=topology_body(evpn_options=options)))
        assert detail.options.status == "unsupported"
        assert detail.options.configuration is None
        assert len(detail.switches) == 1
        assert SECRET_TEXT not in repr(detail)

    def test_missing_options_are_not_an_empty_configuration(self) -> None:
        """Distinguish a missing options field from an explicitly empty object."""
        absent, _ = read(FakeResponse(data=topology_body()))
        empty, _ = read(FakeResponse(data=topology_body(evpn_options={})))
        assert absent.options.status == "absent"
        assert absent.options.configuration is None
        assert empty.options.status == "available"
        assert empty.options.configuration == b"{}"


class TestDetailValidation:
    """Each invalid status, identifier, role, MAC address, or switch list raises a named error."""

    @pytest.mark.parametrize(
        ("scripted", "message"),
        [
            (FakeResponse(status_code=403), "authorization is missing"),  # Token lacks the right
            (FakeResponse(status_code=404), "HTTP 404"),  # Topology not found
            (FakeResponse(status_code=500), "HTTP 500"),  # Server error on the detail read
            (FakeResponse(status_code=None), "no integer HTTP status code"),  # Missing status
            (FakeResponse(data=[topology_body()]), "one EVPN topology object"),  # List instead of object
            (FakeResponse(data=topology_body(id="bbbbbbbb-bbbb-4ccc-8ddd-eeeeeeeeeeee")), "different EVPN topology"),
            (FakeResponse(data=topology_body(org_id=OTHER_ORG_ID)), "org_id names a different organization"),
            (FakeResponse(data=topology_body(switches="not-a-list")), "topology switches must be a list"),
            (FakeResponse(data=topology_body(switches=[switch(role="spine")])), "must be a known EVPN role"),
            (FakeResponse(data=topology_body(switches=[switch(mac="not-a-mac")])), "must be a MAC address"),
            (FakeResponse(data=topology_body(switches=[switch(pod=True)])), "pod must be an integer"),
            (FakeResponse(data=topology_body(switches=[switch(pod=256)])), "outside the allowed range"),
            (FakeResponse(data=topology_body(switches=[switch(uplinks="5c5b35000001")])), "must be a list"),
            (FakeResponse(data=topology_body(switches=[switch(uplinks=["bad"])])), "item 1 must be a MAC"),
            (FakeResponse(data=topology_body(switches=[switch(), switch()])), "repeat one MAC address"),
            (FakeResponse(data=topology_body(switches=[42])), "switch member 1 must be an object"),
        ],
    )
    def test_invalid_response_raises_named_error(self, scripted: FakeResponse, message: str) -> None:
        """Each invalid response fails closed with an error that names the field or the status."""
        with pytest.raises(EvpnDiscoveryError, match=message):  # The error names the field or status
            read(scripted)

    def test_empty_switch_list_is_a_valid_topology(self) -> None:
        """A topology with an empty switch list is valid and yields no switch members."""
        detail, _ = read(FakeResponse(data=topology_body(switches=[])))  # Read the empty topology
        assert detail.switches == ()  # No switch members were returned

    def test_switch_count_above_the_ceiling_is_rejected(self) -> None:
        """A topology with more switch members than the ceiling raises an error instead of truncating."""
        too_many = [switch(mac=f"{index:012x}") for index in range(MAX_SWITCHES + 1)]  # One over the ceiling
        with pytest.raises(EvpnDiscoveryError, match="more than"):  # Excess switch count is rejected
            read(FakeResponse(data=topology_body(switches=too_many)))

    def test_invalid_topology_identifier_is_rejected_before_any_request(self) -> None:
        """A malformed topology identifier fails when the scope is built, so no read can run."""
        with pytest.raises(EvpnDiscoveryError, match="topology_id must be a UUID"):  # Bad identifier
            EvpnTopologyScope(org_id=ORG_ID, topology_id="not-a-uuid", for_site=False, site_id=None)

    def test_foreign_organization_is_rejected_before_projecting_options(self) -> None:
        """Do not process options from a topology outside the requested organization."""
        projector = Mock()
        validator = TopologyDetailValidator(projector)
        scope = EvpnTopologyScope(org_id=ORG_ID, topology_id=TOPOLOGY_ID, for_site=False, site_id=None)
        response = FakeResponse(data=topology_body(org_id=OTHER_ORG_ID, evpn_options={"unknown": SECRET_TEXT}))
        with pytest.raises(EvpnDiscoveryError, match="org_id names a different organization"):
            validator.validate(response, scope)
        projector.assert_not_called()


class TestDetailTransportFailure:
    """A transport failure raises a safe error with no SDK text and no cause."""

    def test_connection_error_text_is_not_exposed(self) -> None:
        """A connection failure with secret text raises a safe error with the cause removed."""
        failure = requests.ConnectionError(f"connection refused with token {SECRET_TEXT}")  # Failure with a secret
        with pytest.raises(EvpnDiscoveryError) as caught:  # Capture the safe error
            read(failure)

        assert SECRET_TEXT not in str(caught.value)  # The message never repeats the SDK text
        assert caught.value.__cause__ is None  # The cause chain is removed
        assert "getOrgEvpnTopology failed before a response" in str(caught.value)  # Safe operation name

    def test_timeout_text_is_not_exposed(self) -> None:
        """A request timeout with secret text raises a safe error with the cause removed."""
        failure = requests.Timeout(f"timed out with token {SECRET_TEXT}")  # Timeout text with a secret
        with pytest.raises(EvpnDiscoveryError) as caught:  # Capture the safe error
            read(failure)

        assert SECRET_TEXT not in str(caught.value)  # The message never repeats the SDK text
        assert caught.value.__cause__ is None  # The cause chain is removed
        assert "getOrgEvpnTopology failed before a response" in str(caught.value)  # Safe operation name
