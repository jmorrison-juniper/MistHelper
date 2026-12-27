"""Test device selection against a simulated source site inventory."""

import json
import sys
from collections.abc import Iterator
from dataclasses import replace
from unittest.mock import Mock
from uuid import UUID

import pytest

from src.interfaces.campus_clone.cli.requests.device_selection import DeviceMap
from src.interfaces.campus_clone.cli.requests.switch import SwitchFlow
from src.interfaces.campus_clone.discovery.evpn.schemas.records.dependencies import FabricDependencies, MemberLinks
from src.interfaces.campus_clone.discovery.inventory_pages.resources.fabric import FabricReport, SwitchRole
from src.interfaces.campus_clone.discovery.inventory_pages.resources.selection import (
    CampusScope,
    DeviceChoices,
    DeviceSurvey,
)
from src.interfaces.campus_clone.domain.device_selection import (
    Device,
    DeviceRequest,
    DeviceSelectionError,
    DeviceSelector,
)
from src.interfaces.campus_clone.domain.selection import SiteScope
from src.interfaces.campus_clone.planning.addressing.placement.preview import PreviewError
from src.mist.access.auth.operator.worker.worker_client import WorkerClient

INVENTORY = (
    Device("aa", "switch", "source"),
    Device("bb", "gateway", "source"),
    Device("cc", "switch", "source"),
)


def test_combines_explicit_ids_and_device_types_without_duplicates() -> None:
    """An ID and a type select their union in inventory order."""
    request = DeviceRequest("SOURCE", ("AA", "bb"), ("SWITCH",))
    result = DeviceSelector().resolve(request, INVENTORY)
    assert tuple(device.identifier for device in result) == ("aa", "bb", "cc")


@pytest.mark.parametrize(
    "selection_request",
    [
        DeviceRequest("source", (), ()),
        DeviceRequest("source", ("missing",), ()),
        DeviceRequest("source", (), ("missing",)),
        DeviceRequest("source", ("aa", "AA"), ()),
        DeviceRequest("source", (), ("switch", "SWITCH")),
    ],
)
def test_rejects_empty_missing_or_duplicate_choices(selection_request: DeviceRequest) -> None:
    """Unresolved or ambiguous choices cannot form a selection."""
    with pytest.raises(DeviceSelectionError):
        DeviceSelector().resolve(selection_request, INVENTORY)


@pytest.mark.parametrize(
    "devices",
    [
        (Device("aa", "switch", "other"),),
        (Device("aa", "switch", "source"), Device("AA", "gateway", "source")),
        (Device("aa", "", "source"),),
    ],
)
def test_rejects_invalid_or_cross_site_inventory(devices: tuple[Device, ...]) -> None:
    """A wrong site, duplicate ID, or missing type invalidates the inventory."""
    with pytest.raises(DeviceSelectionError):
        DeviceSelector().resolve(DeviceRequest("source", ("aa",), ()), devices)


def test_empty_lab_counts_the_union_only_once() -> None:
    """A lab with no devices has a shortage, not a failed inventory read."""
    msp, prod, west, lab, east, first, second = (str(UUID(int=index)) for index in range(1, 8))
    scope = CampusScope(msp, SiteScope(prod, west), SiteScope(lab, east))
    devices = (Device(first, "switch", west), Device(second, "switch", west))
    survey = DeviceSurvey(scope, devices, ())
    choices = DeviceChoices(DeviceRequest(west, (first,), ("switch",)), ("networks",), None)
    lines = survey.report(choices.resolve(devices), {"networks": "Networks"})
    assert "switch: requested 2, lab 0, shortage 2" in lines
    assert lines.count(f"Selected: {first} (switch)") == 1
    assert f"Selected: {second} (switch)" in lines
    with pytest.raises(PreviewError, match="more than once"):
        DeviceSurvey(scope, devices, (Device(first, "switch", east),))
    with pytest.raises(PreviewError, match="no devices"):
        DeviceSurvey(scope, (), ())


def test_model_counts_do_not_substitute_a_different_type_or_an_unknown_model() -> None:
    """Do not count an unselected source, a different type, or missing evidence as an exact match."""
    msp, prod, west, lab, east = (str(UUID(int=index)) for index in range(1, 6))
    scope = CampusScope(msp, SiteScope(prod, west), SiteScope(lab, east))
    source = (
        Device("one", "switch", west, "EX4400"),
        Device("two", "switch", west, "EX4400"),
        Device("three", "switch", west),
        Device("four", "gateway", west, "SRX345"),
    )
    targets = (
        Device("five", "switch", east, "EX4400"),
        Device("six", "gateway", east, "EX4400"),
        Device("seven", "switch", east),
        Device("eight", "switch", east, "ex4400"),
    )
    request = DeviceRequest(west, ("one",), ("switch",))
    selection = DeviceChoices(request, ("routing",), None).resolve(source)
    lines = DeviceSurvey(scope, source, targets).report(selection, {"routing": "Routing"})
    assert "switch model EX4400: requested 2, lab 1" in lines
    assert "switch model ex4400: requested 0, lab 1" in lines
    assert "switch model unavailable: requested 1, lab 1. No match inferred." in lines
    assert not any("SRX345" in line or "gateway model" in line for line in lines)


@pytest.fixture
def survey() -> DeviceSurvey:
    """Supply three identical switches and an independent gateway on each side."""
    msp, prod, west, lab, east = (str(UUID(int=index)) for index in range(1, 6))
    scope = CampusScope(msp, SiteScope(prod, west), SiteScope(lab, east))
    switches = tuple(Device(name, "switch", west, "EX4400") for name in ("A", "B", "C"))
    source = (*switches, Device("D", "gateway", west, "SSR120"))
    targets = tuple(replace(device, identifier="lab-" + device.identifier, site_id=east) for device in source)
    return DeviceSurvey(scope, source, targets)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "1",
        "0:1",
        "-1:1",
        "1:0",
        "2:5",
        "5:2",
        "1:１",
        "a:1",
        "1:2:3",
        "1:1,",
        "1:1,01:2",
        "1:2,2:2",
        "1:4",
        "4:1",
        "1:1," * 200 + "2:2",
        " " * 2048 + "1:1",
    ],
)
def test_map_rejects_invalid_pairs(survey: DeviceSurvey, text: str) -> None:
    """Never interpret an invalid pair as an index or a partial selection."""
    with pytest.raises(PreviewError):
        DeviceMap.parse(survey, text)


@pytest.mark.parametrize("kind,model", [("ap", "AP45"), ("gateway", None), ("gateway", "ssr120")])
def test_map_requires_known_matching_models(survey: DeviceSurvey, kind: str, model: str | None) -> None:
    """Reject unsupported hardware, two unknown models, and case differences."""
    source = replace(survey.source[3], device_type=kind, model=model)
    target = replace(survey.lab[3], device_type=kind, model=model if model != "ssr120" else "SSR120")
    with pytest.raises(PreviewError):
        DeviceMap.parse(DeviceSurvey(survey.scope, (source,), (target,)), "1:1")


def test_map_uses_topology_order(survey: DeviceSurvey) -> None:
    """Keep all three link lists in their own reported order with no inferred reverse links."""
    mapping = DeviceMap.parse(survey, "4:4, 2:1, 1:3, 3:2")
    members = (
        MemberLinks("C", "core", 2, 9, ((3, 2), (2, 3), (3, 2))),
        MemberLinks("A", "border", None, None, (None, None, ())),
        MemberLinks("B", "access", None, None, ((), (), None)),
    )
    roles = tuple(SwitchRole(device.identifier, None, None) for device in survey.lab[:3])
    lab = FabricReport(0, 0, roles, (), "", FabricDependencies(()))
    source = replace(lab, dependencies=FabricDependencies((("fabric", members),)))
    lines = mapping.links(source, lab)
    assert lines[1] == (
        "Lab switch lab-B: role core, pod 2, EVPN ID 9, uplinks lab-A, lab-C, "
        "downlinks lab-C, lab-A, ESI-LAG lab-A, lab-C."
    )
    assert lines[2].endswith("uplinks unavailable, downlinks unavailable, ESI-LAG none.")
    assert lines[3].endswith("uplinks none, downlinks none, ESI-LAG unavailable.")
    split = FabricDependencies((("one", members[:1]), ("two", members[1:])))
    with pytest.raises(PreviewError, match="one source topology"):
        mapping.links(replace(source, dependencies=split), lab)


@pytest.mark.parametrize("changed", ["source", "lab", "neither"])
def test_gateway_map_refreshes_both_lists_without_fabric_reads(survey: DeviceSurvey, changed: str) -> None:
    """Refuse changed lists after selection and avoid any gateway assignment operation."""
    service = Mock()
    service.status.return_value = {"signed_in": True, "msp_operator": True}
    flow = SwitchFlow(service, "session")
    current = survey if changed == "neither" else replace(survey, **{changed: getattr(survey, changed)[::-1]})
    with pytest.MonkeyPatch.context() as patch:
        inventory = Mock(return_value=current)
        patch.setattr(SwitchFlow, "inventory", inventory)
        if changed == "neither":
            assert "gateway SSR120: D -> lab-D" in flow.device_map(survey, "4:4")
        else:
            with pytest.raises(PreviewError, match="inventory changed"):
                flow.device_map(survey, "4:4")
        inventory.assert_called_once_with(survey.scope)
    service.run_campus.assert_not_called()


@pytest.fixture
def reply_client(request: pytest.FixtureRequest) -> Iterator[WorkerClient]:
    """Run a real client against a stand-in worker that prints one fixed reply, then close it."""
    body: bytes = request.param  # The raw reply that the stand-in worker prints
    command = [sys.executable, "-c", "import sys; sys.stdin.readline(); print(sys.argv[1])", body.decode("ascii")]
    client = WorkerClient("session", command=command)  # The client owns the stand-in process
    yield client  # The test drives the client through the switch flow
    client.close()  # End the stand-in process even when the test fails


@pytest.mark.parametrize("reply_client", [b"", b'{"ok":true,"targets":'], indirect=True)
def test_empty_body_and_malformed_json_stop_device_map(survey: DeviceSurvey, reply_client: WorkerClient) -> None:
    """A broken reply cannot prove that a lab switch has no EVPN membership."""
    source = replace(survey.source[0], identifier=str(UUID(int=10)))
    target = replace(survey.lab[0], identifier=str(UUID(int=11)))
    current = DeviceSurvey(survey.scope, (source,), (target,))
    service = Mock()
    service.status.return_value = {"signed_in": True, "msp_operator": True}
    service.run_campus.side_effect = reply_client.request
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(SwitchFlow, "_fabric", Mock())  # Isolate the lab reply from the preceding source read.
        with pytest.raises(PreviewError, match="Check lab switch identities") as failure:
            SwitchFlow(service, "session").device_map(current, "1:1")
    assert not isinstance(failure.value.__context__, json.JSONDecodeError)  # The parser retains the private body.
    service.run_campus.assert_called_once()
    assert service.run_campus.call_args.args[1]["name"] == "fabric_targets"
