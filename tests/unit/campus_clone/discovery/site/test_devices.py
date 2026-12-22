"""Behavior tests for read-only site device inventory with injected fake responses and a write-refusing session."""

import logging
from dataclasses import dataclass, field
from typing import Any

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from src.interfaces.campus_clone.discovery.site.devices.behavior.inventory import DeviceQuery
from src.interfaces.campus_clone.discovery.site.devices.rules.management import ManagementRanges
from src.interfaces.campus_clone.discovery.site.devices.schema.errors import SiteDeviceInventoryError
from src.interfaces.campus_clone.discovery.site.devices.schema.inputs import DeviceInventoryBounds
from src.interfaces.campus_clone.discovery.site.devices.wiring import build_site_device_inventory
from src.interfaces.campus_clone.domain.device_selection import Device, DeviceRequest, DeviceSelector

SITE_ID = "11111111-2222-4333-8444-555555555555"  # Valid site ID that every request uses
OTHER_SITE_ID = "99999999-2222-4333-8444-555555555555"  # Site ID that entries must not name
SECRET_TEXT = "SECRET-TOKEN-VALUE-123"  # Canary text that must never reach an error or a log
DEFAULT_BOUNDS = DeviceInventoryBounds()  # Shared immutable default so no call sits in an argument default


def device_uuid(index: int) -> str:
    """Return a valid, unique device UUID for the given index."""
    return f"00000000-0000-4000-8000-{index:012x}"  # Fixed prefix, index in the last group


def device_entry(index: int, **overrides: Any) -> dict[str, Any]:
    """Build one valid device entry with keyword overrides for the case under test."""
    entry: dict[str, Any] = {"id": device_uuid(index), "site_id": SITE_ID, "type": "ap"}
    entry.update(overrides)  # Apply the case-specific fields
    return entry


def headers(total: Any, limit: Any, page: Any) -> CaseInsensitiveDict[str]:
    """Build the three paging headers in the case-insensitive form that the SDK response uses."""
    return CaseInsensitiveDict({"X-Page-Total": str(total), "X-Page-Limit": str(limit), "X-Page-Page": str(page)})


@dataclass
class FakeResponse:
    """Stand-in for the SDK response with the attributes that the validator reads."""

    status_code: Any = 200  # HTTP status that the fake response reports
    data: Any = field(default_factory=list)  # Body that the fake response reports
    headers: Any = None  # Paging headers that the fake response reports


def build_pages(devices: list[dict[str, Any]], page_size: int) -> dict[int, FakeResponse]:
    """Split the devices into correct pages with correct paging headers, keyed by page number."""
    total = len(devices)  # Total that every page must agree on
    page_count = max(1, (total + page_size - 1) // page_size)  # An empty site still has page 1
    pages: dict[int, FakeResponse] = {}  # Collect the responses by page number
    for page_number in range(1, page_count + 1):  # Build each page in order
        start = (page_number - 1) * page_size  # Index of the first device on this page
        chunk = devices[start : start + page_size]  # Devices that belong on this page
        pages[page_number] = FakeResponse(data=chunk, headers=headers(total, page_size, page_number))
    return pages


class ScriptedDeviceList:
    """Fake read function that returns scripted pages, raises scripted errors, and records each call."""

    def __init__(self, pages: dict[int, object]) -> None:
        """Store the scripted outcome for each page number."""
        self.pages = pages  # Scripted response or exception for each page number
        self.calls: list[dict[str, Any]] = []  # Every call with its arguments

    def __call__(self, mist_session: object, site_id: str, query: DeviceQuery) -> object:
        """Record the call, then return or raise the scripted outcome for the requested page."""
        self.calls.append({"site_id": site_id, **query})
        outcome = self.pages[query["page"]]
        if isinstance(outcome, Exception):  # Simulate a transport failure
            raise outcome
        return outcome


class WriteRefusingSession:
    """Mist session stand-in that serves GET only and fails the test on any write method."""

    def __init__(self, pages: dict[int, FakeResponse]) -> None:
        """Store the GET responses by page number and record each GET query."""
        self.pages = pages  # Responses for the GET requests
        self.get_queries: list[dict[str, Any]] = []  # Every query that the SDK sent

    def mist_get(self, uri: str, query: dict[str, str]) -> FakeResponse:
        """Serve one scripted GET page and record its query."""
        self.get_queries.append({"uri": uri, "query": dict(query)})  # Keep the URI and query for assertions
        return self.pages[int(query["page"])]  # Return the page that the query names

    def mist_post(self, *args: object, **kwargs: object) -> None:
        """Fail the test when any POST reaches the session."""
        raise AssertionError("a write method was called")

    def mist_put(self, *args: object, **kwargs: object) -> None:
        """Fail the test when any PUT reaches the session."""
        raise AssertionError("a write method was called")

    def mist_delete(self, *args: object, **kwargs: object) -> None:
        """Fail the test when any DELETE reaches the session."""
        raise AssertionError("a write method was called")


def discover(
    pages: dict[int, object],
    bounds: DeviceInventoryBounds = DEFAULT_BOUNDS,
    site_id: str = SITE_ID,
) -> tuple[Any, ScriptedDeviceList]:
    """Run discovery against scripted pages and return the result with the fake function for call checks."""
    fake = ScriptedDeviceList(pages)  # Fake read function with the scripted outcomes
    result = build_site_device_inventory(list_function=fake).discover(object(), site_id, bounds)  # Run the discovery
    return result, fake


@pytest.mark.parametrize(
    "settings",
    [
        {"type": "static"},
        {"type": "static", "ip": "192.0.2.17"},
        {"type": "dhcp", "ip": "192.0.2.17", "netmask": "24"},
        {"type": "other"},
        {"type": ""},
        {"type6": None},
        {"ip6": "fe80::1%zone", "netmask6": "/64"},
        {"ip": "192.0.2.17", "netmask": "0.0.0.255"},
        {"ip": "192.0.2.17", "netmask": "255.0.255.0"},
        {"ip": "192.0.2.17", "netmask": "024"},
        {"ip": "192.0.2.17", "netmask": 24},
        {"ip": "192.0.2.17", "netmask": "24", "gateway": "198.51.100.1"},
        {"ip6": "192.0.2.17", "netmask6": "/64"},
        {"ip6": "fd00::1", "netmask6": "/129"},
        {"type6": "static", "ip6": "fd00::1"},
        {"node1": {}},
        None,
    ],
)
def test_management_rejects_ambiguous_settings(settings: object) -> None:
    """Invalid masks and mixed modes must not reduce a management subnet to a host."""
    with pytest.raises(ValueError):
        ManagementRanges.collect({"type": "ap", "ip_config": settings})


@pytest.mark.parametrize(
    "device",
    [
        {"type": "gateway", "ip_config": {}},
        {"type": "ap", "oob_ip_config": {}},
        {"type": "switch", "oob_ip_config": {"ip6": "fd00::1", "netmask6": "/64"}},
        {"type": "switch", "ip_config": {"network": "users", "ip": "192.0.2.1", "netmask": "24"}},
        {"type": "gateway", "oob_ip_config": {"node1": {"node1": {}}}},
    ],
)
def test_management_requires_verified_interface(device: dict[str, object]) -> None:
    """Reject misplaced fields and masks that a network can override."""
    with pytest.raises(ValueError):
        ManagementRanges.collect(device)


def test_gateway_relay_hosts() -> None:
    """Protect exact upstream hosts without inferring a local lease pool or a device subnet."""
    relay = {"type": "relay", "type6": "relay", "servers": ["192.0.2.67"], "serversv6": ["fd00::7"]}
    device = {"type": "gateway", "dhcpd_config": {"enabled": False, "users": relay}}
    assert ManagementRanges.collect(device) == {"192.0.2.67/32", "fd00::7/128"}
    relay["serversv6"] = ["fd00::7%eth0"]
    with pytest.raises(ValueError):
        ManagementRanges.collect(device)


@pytest.mark.parametrize("kind", ["ap", "switch", "gateway"])
def test_lab_device_servers(kind: str) -> None:
    """Protect server hosts even outside the static interface network."""
    device: dict[str, object] = {"type": kind, "ntp_servers": ["fd00::123", "fd00::123"]}
    expected = {"fd00::123/128"}
    if kind != "ap":
        device["dns_servers"] = ["192.0.2.53"]
        expected.add("192.0.2.53/32")
    if kind != "gateway":
        device["ip_config"] = {"ip": "198.51.100.1", "netmask": "24", "dns": ["192.0.2.54"]}
        expected.update(("198.51.100.0/24", "192.0.2.54/32"))
    assert ManagementRanges.collect(device) == expected


@pytest.mark.parametrize(
    "settings", [{"dns_servers": None}, {"ntp_servers": ["clock.invalid"]}, {"ip_config": {"dns": [1]}}]
)
def test_lab_device_server_refusal(settings: dict[str, object]) -> None:
    """Do not discard invalid server evidence when other lists are valid."""
    with pytest.raises(ValueError):
        ManagementRanges.collect({"type": "switch", **settings})


def test_lab_network_interfaces() -> None:
    """Protect dual-stack interfaces and all gateway secondary subnets, not only the primary host."""
    static = {"ip": "192.0.2.3", "netmask": "/24", "ip6": "fd00::2", "netmask6": "64"}
    switch = {"type": "switch", "other_ip_configs": {"users": {**static, "evpn_anycast": True}}}
    gateway = {**static, "secondary_ips": ["198.51.100.1/26", "203.0.113.7/24"]}
    assert ManagementRanges.collect(switch) == {"192.0.2.0/24", "fd00::/64"}
    assert ManagementRanges.collect({"type": "gateway", "ip_configs": {"users": gateway}}) == {
        "192.0.2.0/24",
        "fd00::/64",
        "198.51.100.0/26",
        "203.0.113.0/24",
    }


@pytest.mark.parametrize(
    "device",
    [
        {"type": "ap", "ip_configs": {}},
        {"type": "gateway", "other_ip_configs": {}},
        {"type": "switch", "ip_configs": {}},
        {"type": "switch", "other_ip_configs": {"users": {"type": "static", "ip": "192.0.2.1"}}},
        {"type": "switch", "other_ip_configs": {"users": {"secondary_ips": []}}},
        {"type": "switch", "other_ip_configs": {"users": {"evpn_anycast": 1}}},
        {"type": "switch", "other_ip_configs": {"": {}}},
        {"type": "gateway", "ip_configs": []},
        {"type": "gateway", "ip_configs": {"users": None}},
        {"type": "gateway", "ip_configs": {"users": {"ip6": "fd00::1", "netmask6": "129"}}},
        {"type": "gateway", "ip_configs": {"users": {"unknown": "private"}}},
    ],
)
def test_invalid_lab_interface(device: dict[str, object]) -> None:
    """Do not discard an unresolved network, an unsupported field, or a misplaced assignment."""
    with pytest.raises(ValueError):
        ManagementRanges.collect(device)


@pytest.mark.parametrize("secondary", [None, "192.0.2.1/24", [3], ["192.0.2.1"], ["fd00::1/64"], ["192.0.2.1/33"]])
def test_invalid_secondary_addresses(secondary: object) -> None:
    """A malformed secondary address must stop the complete allocation."""
    with pytest.raises(ValueError):
        ManagementRanges.collect({"type": "gateway", "ip_configs": {"lan": {"secondary_ips": secondary}}})


def test_lab_interface_bounds() -> None:
    """Do not truncate the final interface or secondary subnet to fit the limit."""
    entries = {f"lan-{number}": {"type": "dhcp", "type6": "autoconf"} for number in range(256)}
    device = {"type": "gateway", "ip_configs": entries}
    assert ManagementRanges.collect(device) == set()
    entries["overflow"] = {"ip": "192.0.2.1", "netmask": "24"}
    with pytest.raises(ValueError, match="interface map"):
        ManagementRanges.collect(device)
    secondary = [f"192.0.2.{number}/24" for number in range(256)]
    gateway = {"type": "gateway", "ip_configs": {"lan": {"secondary_ips": secondary}}}
    assert ManagementRanges.collect(gateway) == {"192.0.2.0/24"}
    secondary.append("198.51.100.1/24")
    with pytest.raises(ValueError, match="secondary gateway addresses"):
        ManagementRanges.collect(gateway)


def test_management_dual_stack_and_second_node() -> None:
    """Keep explicit ranges for both address families and both gateway nodes."""
    ap = {"ip": "192.0.2.17", "netmask": "255.255.255.128", "ip6": "fd00::1", "netmask6": "/64"}
    assert ManagementRanges.collect({"type": "ap", "ip_config": ap}) == {"192.0.2.0/25", "fd00::/64"}
    primary = {"type": "static", "ip": "192.0.2.52", "gateway": "192.0.2.49", "netmask": "28"}
    secondary = {"ip": "198.51.100.70", "netmask": "/26"}
    device = {"type": "gateway", "oob_ip_config": {**primary, "node1": secondary}}
    assert ManagementRanges.collect(device) == {"192.0.2.48/28", "198.51.100.64/26"}
    assert ManagementRanges.collect({"type": "ap", "ip_config": {"type": "dhcp", "type6": "autoconf"}}) == set()


def test_single_page_requests_all_types_and_keeps_model_codes_without_names() -> None:
    """Keep the model with the correct device, without the device name."""
    pages = build_pages([device_entry(1), device_entry(2, type="switch", model="EX4400-48P")], page_size=100)
    result, fake = discover(pages)  # Run the discovery
    assert [call["type"] for call in fake.calls] == ["all"]  # Explicit all, not the SDK access-point default
    assert [device.device_type for device in result.devices] == ["ap", "switch"]  # Types come through as reported
    assert result.devices[0].device_id == device_uuid(1)  # Identifier kept in page order
    assert [device.model for device in result.devices] == [None, "EX4400-48P"]
    assert not hasattr(result.devices[0], "name")  # Non-identifier fields are not copied


def test_multi_page_reads_only_implied_pages_in_order() -> None:
    """Three pages are read in order, with the same limit and no extra page request."""
    devices = [device_entry(index) for index in range(1, 6)]  # Five devices with page size two gives three pages
    result, fake = discover(build_pages(devices, page_size=2), DeviceInventoryBounds(page_size=2))
    assert [call["page"] for call in fake.calls] == [1, 2, 3]  # Only the pages that the total implies
    assert {call["limit"] for call in fake.calls} == {2}  # Every request uses the same page size
    assert result.page_count == 3  # Page count reflects the pages that were read
    assert len(result.devices) == 5  # Every device is kept once


def test_empty_site_returns_empty_inventory_from_one_valid_page() -> None:
    """A site with zero devices is valid only when page 1 agrees with the headers."""
    result, fake = discover({1: FakeResponse(data=[], headers=headers(0, 100, 1))})
    assert result.devices == ()  # No devices are invented
    assert len(fake.calls) == 1  # Only page 1 is requested


def test_sdk_wrapper_sends_one_get_and_never_a_write() -> None:
    """The real SDK wrapper sends GET with type all and no name, and no write method runs."""
    pages = build_pages([device_entry(1)], page_size=100)  # One valid page for the wrapper
    session = WriteRefusingSession(pages)  # Session that serves only GET
    result = build_site_device_inventory().discover(session, SITE_ID, DEFAULT_BOUNDS)  # Default SDK read function
    assert len(session.get_queries) == 1  # Exactly one GET for one page
    assert session.get_queries[0]["uri"] == f"/api/v1/sites/{SITE_ID}/devices"  # Site-scoped device path
    assert session.get_queries[0]["query"]["type"] == "all"  # Explicit all filter in the query
    assert "name" not in session.get_queries[0]["query"]  # No name filter is ever sent
    assert len(result.devices) == 1  # The single device is returned


@pytest.mark.parametrize("status", [400, 404, 429])
def test_client_error_statuses_fail_closed(status: int) -> None:
    """Each 4xx status other than auth raises and reports the status without a body."""
    pages = {1: FakeResponse(status_code=status, data=[{"secret": SECRET_TEXT}], headers=headers(0, 100, 1))}
    with pytest.raises(SiteDeviceInventoryError, match=f"client error HTTP {status}") as error:
        discover(pages)
    assert SECRET_TEXT not in str(error.value)  # Response body text never reaches the message


@pytest.mark.parametrize("status", [401, 403])
def test_auth_statuses_name_missing_authorization(status: int) -> None:
    """401 and 403 raise an authorization message, not a generic client error."""
    with pytest.raises(SiteDeviceInventoryError, match="authorization is missing"):
        discover({1: FakeResponse(status_code=status, headers=headers(0, 100, 1))})


@pytest.mark.parametrize("status", [500, 503])
def test_server_error_statuses_fail_closed(status: int) -> None:
    """Each 5xx status raises a server-error message and returns no partial result."""
    with pytest.raises(SiteDeviceInventoryError, match=f"server error HTTP {status}"):
        discover({1: FakeResponse(status_code=status, headers=headers(0, 100, 1))})


@pytest.mark.parametrize("status", [None, "200", True])
def test_non_integer_status_is_never_success(status: object) -> None:
    """A missing, text, or boolean status never counts as HTTP 200."""
    with pytest.raises(SiteDeviceInventoryError, match="integer HTTP status"):
        discover({1: FakeResponse(status_code=status, headers=headers(0, 100, 1))})


def test_transport_failure_hides_sdk_message_and_cause(caplog: pytest.LogCaptureFixture) -> None:
    """A transport error raises a safe error with no cause, and the secret never reaches a message or log."""
    caplog.set_level(logging.DEBUG)  # Capture every log level so a leak cannot hide
    failure = requests.ConnectionError(f"connect failed with {SECRET_TEXT}")  # SDK-like error with a secret
    with pytest.raises(SiteDeviceInventoryError) as error:
        discover({1: failure})
    assert SECRET_TEXT not in str(error.value)  # The message never includes SDK text
    assert error.value.__cause__ is None  # No chained cause carries the SDK text
    assert error.value.__context__ is None  # The handled SDK error is not retained as context
    assert SECRET_TEXT not in caplog.text  # Logs record only the error type name


@pytest.mark.parametrize(
    ("headers_value", "message"),
    [
        (CaseInsensitiveDict({"X-Page-Limit": "100", "X-Page-Page": "1"}), "X-Page-Total is absent"),
        (
            CaseInsensitiveDict({"X-Page-Total": " 0", "X-Page-Limit": "100", "X-Page-Page": "1"}),
            "X-Page-Total is malformed",
        ),
        (
            CaseInsensitiveDict({"X-Page-Total": "-1", "X-Page-Limit": "100", "X-Page-Page": "1"}),
            "X-Page-Total is malformed",
        ),
        (
            CaseInsensitiveDict({"X-Page-Total": "0", "X-Page-Limit": "abc", "X-Page-Page": "1"}),
            "X-Page-Limit is malformed",
        ),
        (
            CaseInsensitiveDict({"X-Page-Total": "0", "X-Page-Limit": "100", "X-Page-Page": ""}),
            "X-Page-Page is malformed",
        ),
        (None, "no paging headers"),
    ],
)
def test_missing_or_malformed_paging_headers_fail_closed(headers_value: Any, message: str) -> None:
    """Each absent, padded, signed, or text header raises instead of counting as an empty page."""
    with pytest.raises(SiteDeviceInventoryError, match=message):
        discover({1: FakeResponse(headers=headers_value, data=[])})


def test_page_number_mismatch_is_rejected() -> None:
    """A response for a different page than the one requested fails closed."""
    with pytest.raises(SiteDeviceInventoryError, match="names page 2 but page 1 was requested"):
        discover({1: FakeResponse(headers=headers(0, 100, 2), data=[])})


def test_page_size_mismatch_is_rejected() -> None:
    """A response that applied a different page size fails closed."""
    with pytest.raises(SiteDeviceInventoryError, match="names page size 50"):
        discover({1: FakeResponse(headers=headers(0, 50, 1), data=[])})


def test_short_page_is_incomplete_evidence() -> None:
    """A page with fewer entries than the headers imply fails instead of returning a partial inventory."""
    pages = {1: FakeResponse(headers=headers(3, 2, 1), data=[device_entry(1)])}  # Page 1 should hold two devices
    with pytest.raises(SiteDeviceInventoryError, match="holds 1 device entries but the paging headers imply 2"):
        discover(pages, DeviceInventoryBounds(page_size=2))


def test_total_drift_between_pages_is_rejected() -> None:
    """A total that changes between pages fails closed as drift."""
    pages = build_pages([device_entry(1), device_entry(2), device_entry(3)], page_size=2)
    pages[2] = FakeResponse(
        data=[device_entry(3), device_entry(4)], headers=headers(4, 2, 2)
    )  # Page 2 claims four in total
    with pytest.raises(SiteDeviceInventoryError, match="page 2 reports 4 devices but page 1 reported 3"):
        discover(pages, DeviceInventoryBounds(page_size=2))


def test_entry_for_another_site_is_rejected() -> None:
    """A device that names a different site fails closed."""
    pages = {1: FakeResponse(headers=headers(1, 100, 1), data=[device_entry(1, site_id=OTHER_SITE_ID)])}
    with pytest.raises(SiteDeviceInventoryError, match="names a different site"):
        discover(pages)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"id": "not-a-uuid"}, "id must be a UUID"),
        ({"site_id": None}, "site_id must be a string"),
        ({"type": None}, "type must be a lowercase device type token"),
        ({"type": "AP"}, "type must be a lowercase device type token"),
    ],
)
def test_malformed_entry_fields_are_rejected(overrides: dict[str, Any], message: str) -> None:
    """A malformed ID, site, or type fails closed."""
    pages = {1: FakeResponse(headers=headers(1, 100, 1), data=[device_entry(1, **overrides)])}
    with pytest.raises(SiteDeviceInventoryError, match=message):
        discover(pages)


def test_entry_that_is_not_an_object_is_rejected() -> None:
    """A list entry in the body fails closed."""
    with pytest.raises(SiteDeviceInventoryError, match="device entry 1 must be an object"):
        discover({1: FakeResponse(headers=headers(1, 100, 1), data=["not-an-object"])})


def test_body_that_is_not_a_list_is_rejected() -> None:
    """A dictionary body fails closed, because the device list schema is a JSON array."""
    with pytest.raises(SiteDeviceInventoryError, match="must be a list of devices"):
        discover({1: FakeResponse(headers=headers(0, 100, 1), data={"results": []})})


def test_duplicate_device_id_across_pages_is_rejected() -> None:
    """A device ID that appears on two pages fails closed, with case ignored."""
    duplicate = device_entry(1)
    upper_case_copy = device_entry(1, id=device_uuid(1).upper())  # Same ID in another letter case
    pages = {
        1: FakeResponse(headers=headers(2, 1, 1), data=[duplicate]),
        2: FakeResponse(headers=headers(2, 1, 2), data=[upper_case_copy]),
    }
    with pytest.raises(SiteDeviceInventoryError, match="repeats an earlier device ID"):
        discover(pages, DeviceInventoryBounds(page_size=1))


def test_excess_total_is_rejected_before_any_extra_request() -> None:
    """A total above max_records fails on page 1 without reading more pages."""
    fake = ScriptedDeviceList(
        build_pages([device_entry(index) for index in range(1, 12)], page_size=10)
    )  # Eleven devices
    bounds = DeviceInventoryBounds(page_size=10, max_pages=5, max_records=10)  # Ceiling of ten devices
    with pytest.raises(SiteDeviceInventoryError, match="above the limit of 10"):
        build_site_device_inventory(list_function=fake).discover(object(), SITE_ID, bounds)
    assert [call["page"] for call in fake.calls] == [1]  # Only page 1 was requested


def test_too_many_pages_is_rejected_before_any_extra_request() -> None:
    """A total that needs more pages than max_pages fails on page 1 without reading more pages."""
    fake = ScriptedDeviceList(
        build_pages([device_entry(index) for index in range(1, 31)], page_size=10)
    )  # Thirty devices
    bounds = DeviceInventoryBounds(page_size=10, max_pages=2)  # Two pages allowed, three needed
    with pytest.raises(SiteDeviceInventoryError, match="needs 3 pages, above the limit of 2"):
        build_site_device_inventory(list_function=fake).discover(object(), SITE_ID, bounds)
    assert [call["page"] for call in fake.calls] == [1]  # Only page 1 was requested


@pytest.mark.parametrize("site_id", ["", "not-a-uuid", "11111111-2222-4333-8444-55555555555", " " + SITE_ID])
def test_malformed_site_id_is_rejected_before_any_request(site_id: str) -> None:
    """A malformed site ID fails before the read function runs."""
    fake = ScriptedDeviceList({})
    with pytest.raises(SiteDeviceInventoryError, match="site_id must be a UUID"):
        build_site_device_inventory(list_function=fake).discover(object(), site_id, DEFAULT_BOUNDS)
    assert fake.calls == []  # No request was sent


@pytest.mark.parametrize(
    "bounds_kwargs", [{"page_size": 0}, {"page_size": 1001}, {"max_pages": 101}, {"max_records": True}]
)
def test_out_of_range_bounds_are_rejected(bounds_kwargs: dict[str, Any]) -> None:
    """Bounds outside the fixed ceilings, or booleans, fail when the bounds object is built."""
    with pytest.raises(SiteDeviceInventoryError):
        DeviceInventoryBounds(**bounds_kwargs)


def test_success_result_lists_unproven_claims() -> None:
    """A successful result names the claims that it does not prove."""
    result, _ = discover({1: FakeResponse(headers=headers(0, 100, 1), data=[])})
    assert "consistent snapshot" in result.not_proven  # Snapshot consistency is not proven
    assert "write authorization" in result.not_proven  # Write rights are not proven
    assert "complete dependencies" in result.not_proven  # Dependencies are not proven


def test_discovery_records_work_with_existing_device_selector() -> None:
    """Resolve a device ID and a device type from the discovered records."""
    result, _ = discover(build_pages([device_entry(1), device_entry(2, type="switch")], page_size=100))
    devices = tuple(Device(record.device_id, record.device_type, record.site_id) for record in result.devices)
    request = DeviceRequest(SITE_ID, (device_uuid(1),), ("switch",))
    selected = DeviceSelector().resolve(request, devices)
    assert [device.identifier for device in selected] == [device_uuid(1), device_uuid(2)]


@pytest.mark.parametrize("bounds", [None, "10", object(), {"page_size": 10}])
def test_non_bounds_object_is_rejected_before_any_get(bounds: Any) -> None:
    """A bounds value of the wrong type fails before the read function runs."""
    fake = ScriptedDeviceList(build_pages([device_entry(1)], page_size=100))
    with pytest.raises(SiteDeviceInventoryError, match="DeviceInventoryBounds object"):
        build_site_device_inventory(list_function=fake).discover(object(), SITE_ID, bounds)
    assert fake.calls == []  # No GET was sent


@pytest.mark.parametrize(
    ("attribute", "value"),
    [("page_size", 0), ("page_size", True), ("max_pages", 101), ("max_records", None)],
)
def test_bounds_mutated_after_construction_are_rejected_before_any_get(attribute: str, value: Any) -> None:
    """A valid bounds object altered after construction fails before the read function runs."""
    fake = ScriptedDeviceList(build_pages([device_entry(1)], page_size=100))
    bounds = DeviceInventoryBounds()
    object.__setattr__(bounds, attribute, value)  # Bypass the frozen dataclass to simulate a later change
    with pytest.raises(SiteDeviceInventoryError):
        build_site_device_inventory(list_function=fake).discover(object(), SITE_ID, bounds)
    assert fake.calls == []  # No GET was sent
