"""Check the terminal workflow with isolated sessions and no real Mist requests."""

import logging
from unittest.mock import Mock, patch

import pytest

import MistHelper
from src.foundation.support.utils.operation_registry import OperationRegistry
from src.interfaces.campus_clone.cli.__main__ import CampusConsole, main
from src.mist.access.auth.operator.sessions.operator_sessions import OpenedSession, OperatorSessionService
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
    assert menus["310"].category == "interactive"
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


def test_login_refusal(operator: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    """Do not echo a worker failure or start a preview on a refused login."""
    operator.open.return_value = OpenedSession(False, "private-failure")
    with patch("builtins.input", side_effect=["1", "operator@example.com"]):
        assert main() != 0
    operator.status.assert_not_called()
    assert "private-" not in capsys.readouterr().out
    operator.close_all.assert_called_once_with()
