"""Check the terminal workflow with isolated sessions and no real Mist requests."""

import logging
from pathlib import Path
from unittest.mock import Mock, call, patch
from uuid import UUID

import pytest

import MistHelper
from src.foundation.support.utils.operation_registry import OperationRegistry
from src.interfaces.campus_clone.cli.__main__ import CampusConsole, main
from src.interfaces.campus_clone.cli.requests.directory import PreviewDirectory
from src.interfaces.campus_clone.planning.addressing.placement.preview import PreviewError
from src.mist.access.auth.operator.sessions.operator_sessions import OpenedSession, OperatorSessionService
from tests.support.campus import OFFLINE_HTTP
from tests.unit.mist_access_auth_operator.sessions import test_operator_sessions as workers
from web_portal.menu_registry import MENU_DESCRIPTIONS


@pytest.fixture
def operator(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Stop before worker creation while preserving the real prompt and planning paths."""
    service = Mock(spec=OperatorSessionService)
    service.open.return_value = OpenedSession(True, "authenticated", "private-session")
    service.status.return_value = {"signed_in": True, "msp_operator": True}
    monkeypatch.setattr(CampusConsole, "service", staticmethod(lambda: service))
    monkeypatch.setattr("getpass.getpass", Mock(side_effect=["private-password", "private-code"]))
    return service


def test_private_menu_exclusions() -> None:
    """Only an operator can start the private login. The shared portal runner cannot use it."""
    menus = MistHelper.menu_actions
    assert menus["310"].category == "destructive" and menus["310"].destructive is True
    assert menus["310"].supports_fast is False
    assert "310" not in OperationRegistry.safe_options(menus)
    assert "310" not in OperationRegistry.interactive_safe_options(menus)
    assert "310" not in MENU_DESCRIPTIONS


@pytest.mark.parametrize("result", [0, 1])
def test_private_cli_dispatch(operator: Mock, result: int) -> None:
    """Preserve the preview result and never resolve a shared account target."""
    args = MistHelper.build_argument_parser().parse_args(["--menu", "310", "--org", "unused", "--site", "unused"])
    answers = ["1", "operator@example.com", "10.1.0.0/24", "192.0.2.0/23", "192.0.2.0/24", "-"]
    with (
        patch("builtins.input", side_effect=answers if not result else [EOFError]),
        patch.object(MistHelper, "_resolve_cli_org_id", side_effect=AssertionError("shared organization")),
        patch.object(MistHelper, "_resolve_cli_site_id", side_effect=AssertionError("shared site")),
        patch.object(MistHelper, "_resolve_cli_device_id", side_effect=AssertionError("shared device")),
        pytest.raises(SystemExit) as stopped,
    ):
        MistHelper.dispatch_main_mode(args)
    assert stopped.value.code == result
    operator.close_all.assert_called_once_with()


def test_menu_dry_run() -> None:
    """The private CLI path must not discard an explicit dry run."""
    args = MistHelper.build_argument_parser().parse_args(["--menu", "310", "--dry-run"])
    with patch("src.interfaces.campus_clone.cli.__main__.main", return_value=0) as campus, pytest.raises(SystemExit):
        MistHelper.dispatch_main_mode(args)
    campus.assert_called_once_with(dry_run=True)


def test_interactive_cancel(operator: Mock) -> None:
    """Return to the menu on cancellation instead of terminating the SSH session."""
    with patch("builtins.input", side_effect=EOFError):
        MistHelper._execute_interactive_menu_action("310", MistHelper.menu_actions["310"].handler, True)
    operator.open.assert_not_called()
    operator.close_all.assert_called_once_with()


def test_cli_preview(operator: Mock, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture) -> None:
    """Show the proposed pair only in the terminal and always close the worker."""
    caplog.set_level(logging.DEBUG)
    answers = ["1", "operator@example.com", "10.1.0.0/24", "192.0.2.0/23", "192.0.2.0/24", "10.1.0.9"]
    with patch("builtins.input", side_effect=answers):
        assert main() == 0
    terminal = capsys.readouterr().out
    assert "10.1.0.9 -> 192.0.3.9" in terminal
    assert "private-" not in terminal + caplog.text
    assert "192.0." not in caplog.text
    operator.close_all.assert_called_once_with()


@pytest.mark.parametrize("stop", [EOFError, KeyboardInterrupt])
def test_cli_cancel(operator: Mock, stop: type[BaseException], capsys: pytest.CaptureFixture[str]) -> None:
    """Do not treat an interrupted host prompt as approval to omit the hosts."""
    prompts = ["1", "operator@example.com", "10.1.0.0/24", "192.0.2.0/23", "192.0.2.0/24", stop]
    with patch("builtins.input", side_effect=prompts):
        assert main() != 0
    assert "192.0.3.0/24" not in capsys.readouterr().out
    operator.close_all.assert_called_once_with()


def test_cli_expiry(operator: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    """Ignore an expired result even when the worker originally confirmed MSP access."""
    operator.status.side_effect = [{"signed_in": True, "msp_operator": True}, {"signed_in": False}]
    prompts = ["1", "operator@example.com", "10.1.0.0/24", "192.0.2.0/23", "192.0.2.0/24", "-"]
    with patch("builtins.input", side_effect=prompts):
        assert main() != 0
    assert "192.0.3.0/24" not in capsys.readouterr().out
    operator.close_all.assert_called_once_with()


@pytest.fixture
def directory(operator: Mock) -> Mock:
    """Expose two organizations and two distinct sites through the existing operator reads."""
    source, target, first, second = (str(UUID(int=index)) for index in range(1, 5))
    operator.run_licensing.return_value = {
        "ok": True,
        "reason": "organizations",
        "organizations": [
            {"org_id": source, "name": "Production", "source": "msp"},
            {"org_id": target, "name": "Lab", "source": "msp"},
        ],
        "discovery_errors": [],
    }
    sites = {source: {"id": first, "name": "East"}, target: {"id": second, "name": "West"}}
    operator.read_org_sites.side_effect = lambda token, org: {
        "ok": True,
        "reason": "read",
        "truncated": False,
        "data": [sites[org]],
    }
    return operator


def test_private_directory_child_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run a real isolated operator worker with synthetic HTTP and no network access."""
    monkeypatch.setattr(workers, "CHILD_WORKER_SCRIPT", OFFLINE_HTTP + workers.CHILD_WORKER_SCRIPT)
    source, lab, first, second, user = (str(UUID(int=index)) for index in range(1, 6))
    routes = workers._operator_routes(user, workers.EMAIL_A, source, msp=True)
    routes["/api/v1/self"][1]["privileges"] = [{"scope": "msp", "msp_id": workers.MSP_ID, "role": "read"}]
    routes[f"/api/v1/msps/{workers.MSP_ID}/orgs"] = [
        200,
        [{"id": source, "name": "North"}, {"id": lab, "name": "Lab"}],
        {"X-Page-Total": "2", "X-Page-Limit": "2", "X-Page-Page": "1"},
    ]
    for org, site, name in ((source, first, "East"), (lab, second, "West")):
        routes[f"/api/v1/orgs/{org}/sites"] = [200, [{"id": site, "org_id": org, "name": name}]]
    harness = workers.Harness(tmp_path, {workers.EMAIL_A: routes})
    try:
        opened = harness.service.open(workers.EMAIL_A, workers.GOOD_PASSWORD, cloud_host=workers.PINNED_CLOUD_HOST)
        assert opened.ok is True and opened.token
        selection = harness.service.run_campus(opened.token, {"op": "campus", "name": "msps", "args": {}})
        assert selection == {"ok": True, "rows": [{"id": workers.MSP_ID, "name": None}]}
        selected = PreviewDirectory(harness.service, opened.token).page((source, lab, first, second))
        assert selected.labels == (
            f"Source: North ({source}) / East ({first})",
            f"Destination: Lab ({lab}) / West ({second})",
        )
    finally:
        harness.service.close_all()


@pytest.mark.parametrize("failure", ["foreign", "malformed", "error", "duplicate"])
def test_invalid_directory_data(directory: Mock, failure: str) -> None:
    """Reject unverified rows and site IDs submitted under the opposite organization."""
    listing = directory.run_licensing.return_value
    if failure == "malformed":
        listing["organizations"] = [None]
    if failure == "error":
        listing["discovery_errors"] = [{"error": "private"}]
    if failure == "duplicate":
        listing["organizations"].append(listing["organizations"][0])
    with pytest.raises(PreviewError) as problem:
        PreviewDirectory(directory, "private-session").page(tuple(str(UUID(int=i)) for i in (1, 2, 4, 3)))
    assert "private" not in str(problem.value)
    assert directory.read_org_sites.call_count == (2 if failure == "foreign" else 0)


def test_cli_site_labels(directory: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    """Recheck the chosen site pair before displaying a manual translation."""
    choices = ["1", "operator@example.invalid", "sites", "1", "2", "1", "1"]
    with patch("builtins.input", side_effect=[*choices, "10.1.0.0/24", "192.0.2.0/23", "192.0.2.0/24", "-"]):
        assert main() == 0
    output = capsys.readouterr().out
    assert "Source: Production" in output and "East" in output
    assert "Destination: Lab" in output and "West" in output
    assert "10.1.0.0/24 -> 192.0.3.0/24" in output
    assert directory.run_licensing.call_args_list == [call("private-session", "organizations", {})] * 3
    assert directory.read_org_sites.call_args_list == [
        call("private-session", str(UUID(int=index))) for index in (1, 2, 1, 2)
    ]
    directory.close_all.assert_called_once_with()


@pytest.mark.parametrize("stop", ["same", "cancel", "stale", "incomplete", "expired"])
def test_cli_site_selection_stops(directory: Mock, stop: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Never print an address proposal for a refused or interrupted pair."""
    replies = ["1", "operator@example.invalid", "sites", "1", "1" if stop == "same" else "2"]
    if stop == "stale":
        reply = directory.run_licensing.return_value
        directory.run_licensing.side_effect = [reply, reply, {**reply, "organizations": reply["organizations"][:1]}]
    if stop == "incomplete":
        directory.read_org_sites.side_effect = None
        directory.read_org_sites.return_value = {"ok": True, "reason": "read", "truncated": True, "data": []}
    if stop == "expired":
        directory.status.side_effect = [directory.status.return_value] * 2 + [{"signed_in": False}]
    answers = [EOFError] if stop == "cancel" else ["1", "1", "10.1.0.0/24", "192.0.2.0/23", "192.0.2.0/24", "-"]
    with patch("builtins.input", side_effect=[*replies, *answers]):
        assert main() == 1
    output = capsys.readouterr().out
    assert "192.0.3.0/24" not in output
    if stop == "expired":
        assert "Production" not in output
    directory.close_all.assert_called_once_with()


def test_gateway_review_in_menu(operator: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    """Show both proposed LAN peers without a second login or any cloud request."""
    settings = '{"via":"lan","type":"internal","local_as":65001,"neighbors":{"10.1.0.2":{"neighbor_as":65001}}}'
    other = settings.replace("10.1.0.2", "10.1.0.1")
    pair = f'{{"gateways":{{"10.1.0.1":{settings},"10.1.0.2":{other}}},"policies":{{}}}}'
    answers = ["1", "operator@example.com", "10.1.0.0/24", "192.0.2.0/23", "192.0.2.0/24", "bgp", pair]
    with patch("builtins.input", side_effect=answers):
        assert main() == 0
    terminal = capsys.readouterr().out
    assert terminal.count('"192.0.3.1"') == 2
    assert terminal.count('"192.0.3.2"') == 2
    assert "Layer 3 eBGP comparison unavailable" in terminal
    assert "not verified" in terminal
    operator.close_all.assert_called_once_with()


def test_fabric_without_gateways(operator: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    """Translate an IPv6 underlay without requiring a gateway pair."""
    fabric = '{"fabric":{"options":{"underlay":{"subnet":"2001:db8:1::/80","use_ipv6":true}},"networks":[]}}'
    answers = ["1", "operator@example.com", "2001:db8:1::/64", "2001:db8:2::/63", "2001:db8:2::/64", "fabric", fabric]
    with patch("builtins.input", side_effect=answers):
        assert main() == 0
    terminal = capsys.readouterr().out
    assert '"subnet": "2001:db8:2:1::/80"' in terminal
    assert '"gateways"' not in terminal
    operator.close_all.assert_called_once_with()


def test_template_review_in_menu(operator: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    """Translate IPv6 switch and service subnets with identical offsets and no gateway pair."""
    templates = (
        '{"templates":{"network_templates":[{"name":"floor","networks":{"blue":{"vlan_id":7,'
        '"subnet6":"2001:db8:1::/80","gateway6":"2001:db8:1::7"}}}],'
        '"services":[{"name":"tools","type":"custom","addresses":["2001:db8:1::/112"]}],'
        '"device_pairs":[{"template":"floor","source":{"name":"live","type":"switch","role":"core","model":"QFX5120"},'
        '"destination":{"name":"lab","type":"switch","role":"core","model":"QFX5120"}}]}}'
    )
    answers = ["1", "operator@example.com", "2001:db8:1::/64", "2001:db8:2::/63", "2001:db8:2::/64"]
    with patch("builtins.input", side_effect=[*answers, "templates", templates]):
        assert main() == 0
    terminal = capsys.readouterr().out
    assert '"gateway6": "2001:db8:2:1::7"' in terminal
    assert '"2001:db8:2:1::/112"' in terminal
    assert '"name": "lab"' in terminal
    assert terminal.count('"role": "core"') == 2
    assert '"gateways"' not in terminal
    operator.close_all.assert_called_once_with()


def test_menu_refuses_existing_template(operator: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    """Do not print a partial translation when the operator reports a destination conflict."""
    text = (
        '{"templates":{"network_templates":[{"name":"floor","networks":{"users":{"vlan_id":40}}}],'
        '"destination_names":{"switch":["FLOOR"]}}}'
    )
    answers = ["1", "operator@example.com", "10.0.0.0/24", "192.0.2.0/23", "192.0.2.0/24", "templates", text]
    with patch("builtins.input", side_effect=answers):
        assert main() == 1
    terminal = capsys.readouterr().out
    assert "The destination already has a switch template name in this plan." in terminal
    assert "Prefix:" not in terminal and "FLOOR" not in terminal
    operator.close_all.assert_called_once_with()


@pytest.mark.parametrize("reason", ["private-failure", "timeout"])
def test_login_refusal(operator: Mock, capsys: pytest.CaptureFixture[str], reason: str) -> None:
    """Do not echo a worker failure or start a preview on a refused login."""
    operator.open.return_value = OpenedSession(False, reason)
    with patch("builtins.input", side_effect=["1", "operator@example.com"]):
        assert main() != 0
    operator.status.assert_not_called()
    output = capsys.readouterr().out
    assert "private-" not in output
    assert ("MSP login timed out" in output) == (reason == "timeout")
    assert ("Check the cloud, account, and verification code" in output) == (reason != "timeout")
    operator.close_all.assert_called_once_with()
