"""Use a private child process to exercise the CLI, session gate, and single-use switch command."""

import json
import logging
import subprocess
import sys
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from src.foundation.support.utils.input_utils import InputUtils
from src.interfaces.campus_clone.cli.__main__ import CampusConsole, main
from src.interfaces.campus_clone.cli.requests.switch import SwitchFlow
from src.interfaces.campus_clone.planning.addressing.placement.preview import PreviewError
from src.mist.access.auth.operator.login.clouds import OperatorCloudCatalog
from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService
from src.mist.access.auth.operator.sessions.session_store import OperatorSessionStore
from src.mist.access.auth.operator.worker.campus import CampusChannel
from src.mist.access.auth.operator.worker.worker import OperatorWorker
from src.mist.access.auth.operator.worker.worker_client import REPO_ROOT, WorkerClient
from tests.integration.campus_clone.resources import test_switch_staging as staging
from tests.support.campus import OFFLINE_HTTP
from tests.unit.mist_access_auth_operator.sessions import test_operator_sessions as workers

CHILD = OFFLINE_HTTP + """
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
out, sys.stdout = sys.stdout, sys.stderr
from tests.support.campus.cloud import EAST, LAB, OTHER, PROD, WEST, CampusTransport
from src.mist.access.auth.operator.worker import worker
folder = Path(sys.argv[1])
cloud = CampusTransport()
if sys.argv[2:] == ["build"]:
    cloud.build_switches()
if sys.argv[2:] == ["map"]:
    cloud.mapped_switches()
    cloud.members[0]["pods"] = [3, 1]
if sys.argv[2:] == ["invalid-profile"]:
    cloud.detail["port_usages"] = {"private-marker": {"mode": "dynamic"}}
if sys.argv[2:] in (["profiles"], ["dual-profile"]):
    cloud.lab_settings.update(ntp_servers=["192.0.2.123"], notes="PRIVATE-SITE")
    cloud.organization_fabric.append({
        "id": OTHER, "org_id": LAB, "for_site": False, "switches": [], "name": "private-lab-core",
        "evpn_options": {"underlay": {"subnet": "172.20.2.0/24"}},
    })
    cloud.devices[WEST][0].update(
        org_id=PROD, networks={"users": {"subnet": "10.0.0.0/24", "vlan_id": 40}},
        other_ip_configs={"users": {"type": "static", "ip": "10.0.0.17", "evpn_anycast": True}},
    )
    if sys.argv[2:] == ["dual-profile"]:
        cloud.options.pop("vs_instances")
        cloud.members[0].update(downlink_ips=["10.1.0.5/31", "10.1.0.8"], router_id="192.0.2.9")
        cloud.organization_fabric[0].update(
            evpn_options={}, switches=[{"mac": "0200000000ab", "role": "core", "downlink_ips": ["172.20.1.5"]}]
        )
        cloud.source_networks[0]["subnet6"] = "2001:db8:2::/64"
        cloud.devices[WEST][0]["networks"]["users"]["subnet6"] = "2001:db8:2::/64"
        cloud.devices[WEST][0]["other_ip_configs"]["users"].update(type6="static", ip6="2001:db8:2::42")
        cloud.members[0]["config"] = {
            key: cloud.devices[WEST][0].pop(key) for key in ("networks", "other_ip_configs")
        }
    profiles = {"floor-link": {"mode": "trunk", "networks": ["users"]}}
    cloud.detail["port_usages"] = profiles
    cloud.expected_switch = {**cloud.expected_switch, "port_usages": profiles}
    controls = {"enabled": True, "all_networks": False, "networks": ["users"], "enable_ip_source_guard": False}
    cloud.detail["dhcp_snooping"] = controls
    cloud.expected_switch["dhcp_snooping"] = controls
    cloud.detail["vrf_instances"] = {"users": {"networks": ["users"], "aggregate_routes": {"10.0.0.128/25": {}}}}
    cloud.expected_switch["vrf_instances"] = {
        "users": {"networks": ["users"], "aggregate_routes": {"172.20.1.128/25": {}}}
    }
    cloud.detail["vrf_instances"]["users"]["evpn_auto_loopback_subnet"] = "10.2.0.0/26"
    cloud.expected_switch["vrf_instances"]["users"]["evpn_auto_loopback_subnet"] = "172.20.4.0/26"
    cloud.detail["vrf_instances"]["users"]["evpn_auto_loopback_subnet6"] = "2001:db8:1::/64"
    cloud.expected_switch["vrf_instances"]["users"]["evpn_auto_loopback_subnet6"] = "fd00:0:0:1::/64"
    cloud.detail["dns_servers"] = ["10.0.0.53"]
    cloud.expected_switch["dns_servers"] = ["172.20.1.53"]
    term = {"name": "fabric-in", "actions": {"local_preference": 180, "accept": True}}
    for document, prefix in ((cloud.detail, "10.0.0.64/26"), (cloud.expected_switch, "172.20.1.64/26")):
        match = {"protocol": ["evpn"], "prefix": [prefix]}
        document["routing_policies"] = {"edge": {"terms": [{**term, "matching": match}]}}
    cloud.gateway["vrf_instances"] = {"lab-routing": {"networks": ["users"]}}
    cloud.gateway["networks"][0]["tenants"] = {"printers": {"addresses": ["10.0.0.9", "10.0.0.192/26"]}}
    relay = {"type": "relay", "type6": "none", "servers": ["10.0.0.67"]}
    cloud.gateway["dhcpd_config"] = {"enabled": True, "users": relay}
    cloud.source_site["gatewaytemplate_id"] = cloud.source_sites[0]["gatewaytemplate_id"] = None
    cloud.source_gateways = [{**cloud.gateway, "site_id": WEST}]
if sys.argv[2:] == ["lost-switch"]:
    cloud.session.mist_post.side_effect = TimeoutError("private")
if sys.argv[2:] == ["inline"]:
    cloud.matched_services()
if sys.argv[2:] == ["linked"]:
    cloud.matched_services()
    cloud.link_policy()
if sys.argv[2:] == ["applications"]:
    cloud.application_policy()
    cloud.gateway["networks"][0]["tenants"] = {"printers": {"addresses": ["10.0.0.112"]}}
    cloud.gateway["service_policies"][0]["tenants"] = ["printers"]
    cloud.services[2]["specs"] = [{"protocol": "tcp", "port_range": "8080,8443"}, {"protocol": ":47"}]
    cloud.gateway["ip_configs"] = {"users": {"type": "static", "ip": "10.0.0.7", "netmask": "/24"}}
if sys.argv[2:] in (["routers"], ["dual-routers"]):
    cloud.router_interfaces(ipv6=sys.argv[2:] == ["dual-routers"])
    if sys.argv[2:] == ["dual-routers"]:
        cloud.options.pop("vs_instances")
        cloud.shared_switch()
        for suffix, name in enumerate(("bgp-only", "policy-only"), 3):
            cloud.source_networks.append({
                "id": f"00000000-0000-0000-0000-00000000010{suffix}", "org_id": PROD,
                "name": name, "subnet": f"10.{suffix}.0.0/28",
                "tenants": {name + "-clients": {"addresses": [f"10.{suffix}.0.9"]}},
            })
        cloud.devices[WEST][1]["bgp_config"]["inside"]["networks"].append("bgp-only")
        cloud.devices[WEST][2]["routing_policies"]["edge"]["terms"][0]["matching"]["network"] = ["policy-only"]
        cloud.expected_switch = {"name": "lab-floor", "networks": {"users": {"vlan_id": 40, "subnet": "172.20.2.0/24"}}}
    for index in (1, 2):
        router = cloud.devices[WEST][index]
        router["networks"][0]["tenants"] = {"local-tools": {"addresses": [f"10.0.0.10{index}"]}}
        settings = router["ip_configs"]["users"]
        settings["netmask"] = "/24"
        settings["secondary_ips"].append(f"10.2.0.1{index}/26")
    cloud.devices[EAST][0]["other_ip_configs"] = {"private-transit": {"ip": "172.20.1.77", "netmask": "/24"}}
    cloud.devices[WEST][2]["extra_routes"] = {"10.0.0.64/26": {"via": "10.0.0.17"}}
cloud.session.get_cloud.return_value = "api.mist.com"
worker.login_operator_session = Mock(return_value=SimpleNamespace(reason=worker.REASON_AUTHENTICATED))
def commands():
    '''Keep the test storage dependency outside the real worker login deadline.'''
    storage_ready = False
    for line in sys.stdin:
        if not storage_ready and json.loads(line).get("op") == "campus_switch":
            from src.operations.execution.firmware_policy.recovery.backup import BackupAccess
            owner = "S-1-5-21-1"
            BackupAccess.windows_document = Mock(return_value={
                "current": owner, "owner": owner, "null_dacl": False,
                "rules": [{"sid": owner, "allowed": True, "rights": 1}]
            })
            storage_ready = True
        yield line
def send(line):
    corrupt = len(sys.argv) == 3 and sys.argv[2] in {"", '{"ok":true,'}
    if corrupt and cloud.session.mist_post.called and json.loads(line).get("status") == "created":
        line = sys.argv[2]
    print(line, file=out, flush=True)
sys.exit(worker.run_stdio_worker(cloud.session, commands(), send, export_directory=folder))
"""


def private_client(identifier: str, _email: str, directory: Path) -> WorkerClient:
    """Keep the parent transport and replace only the child login and Mist responses."""
    return WorkerClient(identifier, command=[sys.executable, "-c", CHILD, str(directory)], export_directory=directory)


def test_cli_interrupted_pair(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Use two new logins to recover a switch interruption and a gateway that never started."""

    def interrupted(identifier: str, _email: str, directory: Path) -> WorkerClient:
        """Keep the synthetic ACL and timeout inside each isolated child."""
        command = [sys.executable, "-c", CHILD, str(directory), "lost-switch"]
        return WorkerClient(identifier, command=command, export_directory=directory)

    service = OperatorSessionService(OperatorSessionStore(), interrupted, tmp_path)
    clouds = [entry["host"] for entry in OperatorCloudCatalog.choices()]
    login = [str(clouds.index(workers.PINNED_CLOUD_HOST) + 1), "operator@example.invalid"]
    location = ["1", "1", "2", "1", "1", "lab-floor"]
    review = [*login, "pair", *location, "auto", staging.POOL.pool, staging.POOL.protected]
    prompts = [*review, *login, "result", *location, *login, "gateway-result", *location]
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""] * 3),
        patch("builtins.input", side_effect=prompts),
        patch.object(InputUtils, "_terminal_line", return_value="CONFIRM") as terminal,
    ):
        assert main() == 1
        assert "Gateway: Skipped" in capsys.readouterr().out
        assert main() == 0
        result = capsys.readouterr().out
        assert "Do not submit again" in result and "No matching name" in result
        assert main() == 0
        assert "Skipped. Check the switch result first." in capsys.readouterr().out
        terminal.assert_called_once()


def test_offline_child_avoids_socket_probe(tmp_path: Path) -> None:
    """Reject early network probes and unrelated SDK work during a private test login."""
    probe = """
import atexit
import sys
mode, policy = sys.get_lazy_imports(), sys.get_lazy_imports_filter()
@atexit.register
def check_imports():
    optional = {"hvac", "keyring", "mistapi.api.v1.orgs.alarms"}
    print("optional:", sorted(optional.intersection(sys.modules)), file=sys.__stdout__)
    print("restored:", sys.get_lazy_imports() == mode and sys.get_lazy_imports_filter() is policy, file=sys.__stdout__)
    from mistapi.api.v1.orgs.alarms import countOrgAlarms
    print("available:", countOrgAlarms.__module__, file=sys.__stdout__)
def observe(event, args):
    if event == "socket.bind":
        print(event, file=sys.__stdout__)
sys.addaudithook(observe)
"""
    child = subprocess.run(
        [sys.executable, "-c", probe + CHILD, str(tmp_path)],
        cwd=REPO_ROOT,
        input="",
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert child.returncode == 0
    assert "socket.bind" not in child.stdout
    assert child.stdout.splitlines()[-3:] == [
        "optional: []",
        "restored: True",
        "available: mistapi.api.v1.orgs.alarms",
    ]


def test_generic_worker_defers_optional_work_until_requested() -> None:
    """Keep planning, file writers, and the history console outside the private login deadline."""
    script = """
import sys
from src.mist.access.auth.operator.worker.worker import OperatorWorker
worker = OperatorWorker(None)
optional = {'src.mist.access.auth.operator.worker.campus.staging', 'src.foundation.support.utils.rate_limiting',
            'src.operations.exporting.export.data_exporter', 'web_portal.services.data_browser',
            'flask', 'src.interfaces.portals.licensing_comparison.routes',
            'src.interfaces.portals.licensing_comparison.export.history.routes',
            'src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes',
            'src.interfaces.portals.licensing_comparison.export.cli',
            'src.interfaces.portals.licensing_comparison.export.history.writers'}
print('startup:', sorted(optional.intersection(sys.modules)))
from src.interfaces.portals.licensing_comparison import licensing_comparison_bp
from flask import Flask
app = Flask(__name__)
app.register_blueprint(licensing_comparison_bp)
for path in sorted(rule.rule for rule in app.url_map.iter_rules() if 'license-history' in rule.rule):
    print(path)
"""
    child = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,  # Match the worker launch when CI installs dependencies without the editable project.
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=60,
    )
    assert child.stdout.strip().splitlines()[-7:] == [
        "startup: []",
        "/api/license-history/download/<filename>",
        "/api/license-history/export",
        "/api/license-history/export-jobs/<identifier>",
        "/api/license-history/organizations",
        "/license-history",
        "/license-history/state",
    ]


def test_worker_gate(tmp_path: Path) -> None:
    """Reject an unauthenticated request, a general operation, and a late approval."""
    cloud = staging.Cloud(tmp_path)
    command = {"op": "campus_switch", "name": "review", "args": asdict(staging.REQUEST)}
    assert OperatorWorker(cloud.session).handle(command) == {"ok": False, "reason": "not_authenticated"}
    store = OperatorSessionStore(ttl=timedelta(seconds=60))
    service = OperatorSessionService(store, private_client, tmp_path)
    client = Mock(spec=WorkerClient)
    client.export_directory = None
    token = store.open_session(cloud.identity, client)
    assert service.run_campus(token, {"op": "shutdown"})["reason"] == "command_not_allowed"
    session = store.resolve(token)
    with session.gate:
        assert service.run_campus(token, command)["reason"] == "busy"
    decision = {"op": "campus_switch", "name": "apply", "args": {"reference": "a" * 64, "answer": "CONFIRM"}}
    assert service.run_campus(token, decision)["reason"] == "session_expiring"
    client.request.assert_not_called()
    service.close(token)
    assert service.run_campus(token, command)["reason"] == "session_not_found"
    cloud.session.mist_get.assert_not_called()


def test_missing_private_storage(tmp_path: Path) -> None:
    """Missing or misplaced session directories cannot select a result database."""
    cloud = staging.Cloud(tmp_path)
    message = {"op": "campus_switch", "name": "review", "args": asdict(staging.REQUEST)}
    for directory in (None, tmp_path, tmp_path / "operator_exports" / "missing"):
        reply = CampusChannel(directory).run(cloud.session, cloud.identity, message)
        assert reply == {"ok": False, "reason": "switch_unavailable"}
    cloud.session.mist_get.assert_not_called()
    cloud.session.mist_post.assert_not_called()


def test_child_switch_replay(tmp_path: Path) -> None:
    """Run selection, approval, and recovery through the real bounded process protocol."""
    service = OperatorSessionService(OperatorSessionStore(), private_client, tmp_path)
    try:
        opened = service.open("operator@example.invalid", workers.GOOD_PASSWORD, cloud_host=workers.PINNED_CLOUD_HOST)
        assert opened.ok is True and opened.token
        command = {"op": "campus_switch", "name": "review", "args": asdict(staging.REQUEST)}
        review = service.run_campus(opened.token, command)
        assert review["ok"] is True and review["review"]["source"] == ["Production", "West"]
        args = {"reference": review["reference"], "answer": "CONFIRM"}
        decision = {"op": "campus_switch", "name": "apply", "args": args}
        invalid = {**decision, "args": {**args, "body": staging.TRANSLATED}}
        assert service.run_campus(opened.token, invalid)["reason"] == "command_not_allowed"
        other = service.open("other@example.invalid", workers.GOOD_PASSWORD, cloud_host=workers.PINNED_CLOUD_HOST)
        assert other.ok is True and other.token != opened.token
        assert service.run_campus(other.token, decision)["reason"] == "invalid_switch_review"
        assert service.run_campus(opened.token, decision) == {"ok": True, "status": "created"}
        assert service.run_campus(opened.token, decision)["reason"] == "invalid_switch_review"
    finally:
        service.close_all()
    assert (tmp_path / "operator_exports" / ".campus" / "results.sqlite3").is_file()


@pytest.mark.parametrize("damage", [b"", b'{"ok":true,'], ids=["empty", "truncated"])
def test_empty_body_and_malformed_json_after_create(tmp_path: Path, damage: bytes) -> None:
    """Lose the actual child reply after creation. Only a new login can recover the saved result."""

    def interrupted(identifier: str, _email: str, directory: Path) -> WorkerClient:
        """Damage only the successful creation reply, not login, review, or history reads."""
        command = [sys.executable, "-c", CHILD, str(directory), damage.decode("ascii")]
        return WorkerClient(identifier, command=command, export_directory=directory)

    with pytest.raises(json.JSONDecodeError) as invalid:
        json.loads(damage)
    assert invalid.value.pos == len(damage)
    service = OperatorSessionService(OperatorSessionStore(), interrupted, tmp_path)
    try:
        login = ("operator@example.invalid", workers.GOOD_PASSWORD, None, workers.PINNED_CLOUD_HOST)
        opened = service.open(*login)
        flow = SwitchFlow(service, opened.token)
        review = flow.inspect(staging.REQUEST)
        assert not isinstance(review, str)
        with pytest.raises(PreviewError, match="Do not submit again"):
            flow.decide(review.reference, "CONFIRM")
        assert service.status(opened.token) == {"signed_in": False}
        fresh = service.open(*login)
        scope = asdict(staging.REQUEST)
        del scope["allocation"]
        reply = service.run_campus(fresh.token, {"op": "campus_switch", "name": "result", "args": scope})
        assert reply == {"ok": True, "status": "created"}
    finally:
        service.close_all()


@pytest.mark.parametrize("loss", ["timeout", "logout"])
def test_lost_worker(tmp_path: Path, loss: str) -> None:
    """A failed worker loses its session. Logout during a read also hides the late result."""
    cloud = staging.Cloud(tmp_path)
    store = OperatorSessionStore()
    service = OperatorSessionService(store, private_client, tmp_path)
    client = Mock(spec=WorkerClient, export_directory=None, session_id="test-worker")
    token = store.open_session(cloud.identity, client)
    message = {"op": "campus", "name": "msps", "args": {}}

    def exchange(*_args: object) -> dict[str, object]:
        """Simulate an operator logout after dispatch, before the private reply arrives."""
        if loss == "timeout":
            return {"ok": False, "reason": "timeout"}
        service.close(token)
        return {"ok": True, "rows": [{"id": staging.MSP, "name": "private"}]}

    client.request.side_effect = exchange
    reason = "timeout" if loss == "timeout" else "session_not_found"
    assert service.run_campus(token, message) == {"ok": False, "reason": reason}
    assert service.status(token) == {"signed_in": False}
    client.request.assert_called_once_with("test-worker", message, 150.0)
    client.close.assert_called_once()


@pytest.mark.parametrize("mode,components", [("applications", "1,4,5,7"), ("routers", "1,5,6,8")])
def test_cli_gateway_services(tmp_path: Path, capsys: pytest.CaptureFixture[str], mode: str, components: str) -> None:
    """Show ordered rules and the translated subnet without offering an incomplete review."""

    def client(identifier: str, _email: str, directory: Path) -> WorkerClient:
        """Use a network-blocked child with the source service dependencies."""
        command = [sys.executable, "-c", CHILD, str(directory), mode]
        return WorkerClient(identifier, command=command, export_directory=directory)

    service = OperatorSessionService(OperatorSessionStore(), client, tmp_path)
    hosts = [entry["host"] for entry in OperatorCloudCatalog.choices()]
    login = [str(hosts.index(workers.PINNED_CLOUD_HOST) + 1), "operator@example.invalid"]
    choices = ["devices", "1", "1", "2", "1", "1", "1,type:gateway", components, "172.20.0.0/21", "172.20.0.0/24"]
    if mode == "routers":
        choices.append("-")  # Keep the read-only exit independent of profile creation.
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=[*login, *choices]),
        patch.object(InputUtils, "_terminal_line") as terminal,
    ):
        status = main()
        output = capsys.readouterr().out
        terminal.assert_not_called()
    assert status == 0
    if mode == "routers":
        assert "Device routing: two source gateways." in output and "PRIVATE-DEVICE" not in output
        assert "private-transit" not in output and "172.20.1.77" not in output
        assert "172.20.2.12" in output and "172.20.2.13" in output and "172.20.2.128/25" in output
        assert '"bfd_multiplier": 3' in output and '"bfd_multiplier": 4' in output
        assert '"accept": true' in output and '"accept": false' in output
        assert "172.20.2.3: BFD multiplier 4 differs from 3." in output
        assert "172.20.2.64/26" in output and "172.20.2.17" in output
        assert "172.20.2.61" in output and "172.20.2.62" in output
        assert "local-tools" in output and "172.20.2.101" in output and "172.20.2.102" in output
        assert "10.0.0.101" not in output and "10.0.0.102" not in output
        assert "172.20.2.71/24" in output and "172.20.2.72/24" in output and "10.0.0.71" not in output
        assert "172.20.4.11/26" in output and "172.20.4.12/26" in output and "10.2.0.11" not in output
        return
    assert "Application services: 3." in output
    assert "printers" in output and "172.20.1.112" in output and "10.0.0.112" not in output
    assert output.index("8080,8443") < output.index('"protocol": ":47"')
    assert '"ip": "172.20.1.7"' in output and '"ip": "10.0.0.7"' not in output
    assert output.index('"action": "deny"') < output.index('"action": "allow"')
    assert "172.20.1.64/26" in output and "10.0.0.64/26" not in output
    assert "Lab service tools: missing." in output and "PRIVATE-MARKER" not in output
    assert "No service or template will change." in output


def policy_client(identifier: str, _email: str, directory: Path) -> WorkerClient:
    """Use the same isolated transport for the selected gateway and both service lists."""
    command = [sys.executable, "-c", CHILD, str(directory), "inline"]
    return WorkerClient(identifier, command=command, export_directory=directory)


def linked_client(identifier: str, _email: str, directory: Path) -> WorkerClient:
    """Exercise a link and an inline rule through the private worker channel."""
    command = [sys.executable, "-c", CHILD, str(directory), "linked"]
    return WorkerClient(identifier, command=command, export_directory=directory)


@pytest.mark.parametrize("paired", [False, True])
def test_cli_linked_policy(tmp_path: Path, capsys: pytest.CaptureFixture[str], paired: bool) -> None:
    """Confirm a lab link after the operator sees the expanded source rule."""
    service = OperatorSessionService(OperatorSessionStore(), linked_client, tmp_path)
    prompts = selected_prompts("1,3,4,5,7" if paired else "1,4,5,7", dual_stack=False)
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=prompts),
        patch.object(InputUtils, "_terminal_line", return_value="CONFIRM"),
    ):
        assert main() == 0
    output = capsys.readouterr().out
    assert 'Verified lab policy links in rule order: ["first"]' in output
    assert '"failover_policy": "non_revertible"' in output and '"client_limit_down": 0' in output
    assert "servicepolicy_id" not in output and "PRIVATE-MARKER" not in output
    assert output.index('"action": "deny"') < output.index('"action": "allow"')
    assert ("Gateway: Created and verified" if paired else "Created and verified one unattached template") in output


@pytest.mark.parametrize("answer", ["CONFIRM", "confirm", "dry"])
@pytest.mark.parametrize("paired", [False, True])
def test_cli_inline_policy(tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: str, paired: bool) -> None:
    """Review translated service definitions in the real worker without attaching a template."""
    service = OperatorSessionService(OperatorSessionStore(), policy_client, tmp_path)
    prompts = selected_prompts("1,3,4,5,7" if paired else "1,4,5,7", dual_stack=False)
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=prompts),
        patch.object(InputUtils, "_terminal_line", return_value=answer) as terminal,
    ):
        assert main(dry_run=answer == "dry") == 0
    output = capsys.readouterr().out
    assert "Verified service references only" in output and "PRIVATE-MARKER" not in output
    assert '"app_subcategories": ["Video", "Audio"]' in output
    assert '"service_limit_up": 300000' in output and '"sle_enabled": false' in output
    assert '"local_routing": false' in output and '"appqoe": {"enabled": true}' in output
    assert output.count("172.20.1.64/26") >= 2 and "10.0.0.64/26" not in output
    assert terminal.call_count == int(answer != "dry")
    if paired:
        assert "Review only the unattached switch and gateway templates" in output
        assert ("Switch: Created and verified" in output) == (answer == "CONFIRM")
        assert ("Gateway: Created and verified" in output) == (answer == "CONFIRM")
    else:
        assert ("Created and verified one unattached template" in output) == (answer == "CONFIRM")


@pytest.mark.parametrize("answer", ["CONFIRM", "confirm"])
def test_cli_independent_switch(tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: str) -> None:
    """Retain the gateway report but require a separate decision for the switch alone."""

    def client(identifier: str, _email: str, directory: Path) -> WorkerClient:
        """Use the same private worker as the gateway service comparison."""
        command = [sys.executable, "-c", CHILD, str(directory), "applications"]
        return WorkerClient(identifier, command=command, export_directory=directory)

    service = OperatorSessionService(OperatorSessionStore(), client, tmp_path)
    prompts = selected_prompts("1,3,4,5,7", dual_stack=False)
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=prompts),
        patch.object(InputUtils, "_terminal_line", return_value=answer) as terminal,
    ):
        assert main() == 0
    output = capsys.readouterr().out
    assert "Lab service tools: missing." in output and output.count("Gateway template blocked") == 2
    assert "Review only the unattached switch template." in output
    assert "Create one unattached switch template: lab-floor" in output
    assert output.count("Prefix: 10.1.0.0/24 -> 172.20.2.0/24") == 2 and "Gateway: Created" not in output
    expected = "Created and verified one unattached template" if answer == "CONFIRM" else "Canceled the review."
    assert expected in output
    terminal.assert_called_once()


@pytest.mark.parametrize("choice", ["1,type:gateway", "q"])
def test_cli_device_request(tmp_path: Path, capsys: pytest.CaptureFixture[str], choice: str) -> None:
    """Select one ID and one type through the real worker without a template name or approval."""
    service = OperatorSessionService(OperatorSessionStore(), private_client, tmp_path)
    clouds = [entry["host"] for entry in OperatorCloudCatalog.choices()]
    login = [str(clouds.index(workers.PINNED_CLOUD_HOST) + 1), "operator@example.invalid"]
    prompts = [*login, "devices", "1", "1", "2", "1", "1", choice, "1,3,4,5,6", "172.20.0.0/22", "172.20.0.0/24", "-"]
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=prompts),
        patch.object(InputUtils, "_terminal_line") as terminal,
    ):
        assert main() == (1 if choice == "q" else 0)
        output = capsys.readouterr().out
        terminal.assert_not_called()
    if choice == "q":
        assert "Device selection was cancelled" in output and "shortage" not in output
    else:
        assert "gateway: requested 1, lab 0, shortage 1" in output
        assert "switch: requested 1, lab 1, shortage 0" in output
        assert "switch model EX4400-48P: requested 1, lab 0" in output
        assert "switch model EX4100-48P: requested 0, lab 1" in output
        assert "gateway model unavailable: requested 1, lab 0. No match inferred." in output
        assert "Routing, BGP, and BFD" in output and staging.OTHER in output
        assert f"Source switch template: direct {staging.FLOOR}. Derived: {staging.FLOOR}." in output
        assert f"Lab site template: direct missing. Derived: {staging.NEW}." in output
        assert "Lab router template: direct missing. Derived: unavailable." in output
        assert f"Source switch {staging.FLOOR}: role border, topology {staging.OTHER}." in output
        assert "Source site topologies: 1. Unmatched members: 1." in output
        assert "Source organization networks: 2 supported, 0 blocked." in output
        assert "Distinct lab switch and gateway template prefixes checked: 0." in output
        assert "Lab interface, route, VRF, DNS, NTP, and DHCP relay prefixes checked: 0." in output
        assert "Lab site and organization EVPN prefixes checked: 0." in output
        assert "Source routing reference: voice -> users" in output
        assert "Source unresolved network: transit" in output
        assert "10.0.0.0/24 -> 172.20.1.0/24" in output and "10.1.0.0/24 -> 172.20.2.0/24" in output
        assert '"gateway": "172.20.1.9"' in output and '"as_base": 64512' in output
        assert '"network_templates"' in output and '"gateway_templates"' in output
        assert '"router_id": "172.20.1.2"' in output and '"gateway": "172.20.1.1"' in output
        assert output.count("Prefix: 10.0.0.0/24 -> 172.20.1.0/24") == 1
        assert '"name": "voice"' not in output
        assert "Settings unavailable in this comparison: Routing, BGP, and BFD" in output
        assert "Lab site topologies: 0. Unmatched members: 0." in output
        assert "0200000000ab" not in output and "02:00:00:00:00:AB" not in output
    assert not (tmp_path / "operator_exports" / ".campus").exists()


def test_cli_refused_profile(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Return a safe correction from a private selected comparison, not the profile name."""

    def client(identifier: str, _email: str, directory: Path) -> WorkerClient:
        """Run the production worker with a synthetic unsupported profile."""
        command = [sys.executable, "-c", CHILD, str(directory), "invalid-profile"]
        return WorkerClient(identifier, command=command, export_directory=directory)

    service = OperatorSessionService(OperatorSessionStore(), client, tmp_path)
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=selected_prompts("1,3,5")),
        patch.object(InputUtils, "_terminal_line") as terminal,
    ):
        assert main() == 1
    output = capsys.readouterr().out
    assert "source switch port_usages" in output and "private-marker" not in output
    terminal.assert_not_called()


def profile_client(identifier: str, _email: str, directory: Path) -> WorkerClient:
    """Include a local trunk profile in the selected source template."""
    command = [sys.executable, "-c", CHILD, str(directory), "profiles"]
    return WorkerClient(identifier, command=command, export_directory=directory)


def dual_profile_client(identifier: str, _email: str, directory: Path) -> WorkerClient:
    """Use one dual-stack VLAN in the real worker for both operator interfaces."""
    command = [sys.executable, "-c", CHILD, str(directory), "dual-profile"]
    return WorkerClient(identifier, command=command, export_directory=directory)


def selected_prompts(components: str, *, dual_stack: bool = True) -> list[str]:
    """Select a fabric and a lab pool without supplying the final decision."""
    clouds = [entry["host"] for entry in OperatorCloudCatalog.choices()]
    login = [str(clouds.index(workers.PINNED_CLOUD_HOST) + 1), "operator@example.invalid"]
    choices = ["devices", "1", "1", "2", "1", "1", "1,type:gateway", components]
    if not dual_stack:
        return [*login, *choices, staging.POOL.pool, staging.POOL.protected, "lab-floor"]
    return [*login, *choices, "172.20.0.0/21,fd00::/62", f"{staging.POOL.protected},fd00::/64", "lab-floor"]


@pytest.mark.parametrize("components,dry_run", [("1,3,5", True), ("1,2,3,4,5", False)])
def test_cli_selected_review(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], components: str, dry_run: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """Keep the selected scope and fabric range through a fresh, separate template decision."""
    service = OperatorSessionService(OperatorSessionStore(), profile_client, tmp_path)
    caplog.set_level(logging.INFO, logger=WorkerClient.__module__)
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=selected_prompts(components)),
        patch.object(InputUtils, "_terminal_line", return_value="CONFIRM") as terminal,
    ):
        assert main(dry_run=dry_run) == 0
    output = capsys.readouterr().out
    assert output.count("Prefix: 10.1.0.0/24 -> 172.20.3.0/24") == 2
    assert output.count("Prefix: 10.2.0.0/26 -> 172.20.4.0/26") == 2
    assert '"evpn_auto_loopback_subnet": "172.20.4.0/26"' in output
    assert output.count("Prefix: 2001:db8:1::/64 -> fd00:0:0:1::/64") == 2
    assert '"evpn_auto_loopback_subnet6": "fd00:0:0:1::/64"' in output
    assert "172.20.1.53" in output and "10.0.0.53" not in output
    assert "fabric-in" in output and "172.20.1.64/26" in output and "10.0.0.64/26" not in output
    assert "Lab interface, route, VRF, DNS, NTP, and DHCP relay prefixes checked: 1." in output
    assert "PRIVATE-SITE" not in output and "192.0.2.123" not in output
    assert "private-lab-core" not in output and "Lab site and organization EVPN prefixes checked:" in output
    assert "Before each creation, the worker checks source devices, networks, and EVPN again." in output
    assert "Source prefixes: selected fabric comparison." in output
    assert ("172.20.1.17" in output and '"evpn_anycast": true' in output) == (not dry_run)
    assert "10.0.0.17" not in output
    assert ('"lab-routing"' in output) == (not dry_run)
    assert ("printers" in output and "172.20.1.192/26" in output) == (not dry_run)
    assert "10.0.0.192/26" not in output
    assert ("172.20.1.67" in output) == (not dry_run)
    assert ("Source gateway assignment: derived only." in output) == (not dry_run)
    assert ("Direct source sites for the gateway template: 0." in output) == (not dry_run)
    assert "10.0.0.67" not in output
    assert '"aggregate_routes": {"172.20.1.128/25": {}}' in output
    assert '"floor-link"' in output and '"networks": ["users"]' in output
    assert '"dhcp_snooping"' in output and '"enable_ip_source_guard": false' in output
    assert "Member 1: selected" in output and "Member 2: unmatched" in output
    assert "0200000000cc" not in output and "0200000000ab" not in output
    assert "Create one unattached switch template: lab-floor" in output
    if dry_run:
        terminal.assert_not_called()
        assert "Canceled" in output and "Created and verified" not in output
    else:
        terminal.assert_called_once()
        assert "Switch: Created and verified" in output and "Gateway: Created and verified" in output


def build_client(identifier: str, _email: str, directory: Path) -> WorkerClient:
    """Exercise EVPN generation through the real private worker protocol."""
    command = [sys.executable, "-c", CHILD, str(directory), "build"]
    return WorkerClient(identifier, command=command, export_directory=directory)


@pytest.mark.parametrize("answer,dry_run", [("CONFIRM", False), ("confirm", False), ("CONFIRM", True)])
def test_cli_evpn_build(tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: str, dry_run: bool) -> None:
    """Verify a separate decision, the reviewed field set, and persistent recovery after login."""
    service = OperatorSessionService(OperatorSessionStore(), build_client, tmp_path)
    start = selected_prompts("1")[:2]
    sites = ["1", "1", "2", "1", "1"]
    prompts = [*start, "build", *sites, "1:2,2:1", "lab-floor", staging.POOL.pool, staging.POOL.protected]
    lookup = [*start, "build-result", *sites, "lab-floor"]
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""] * 2),
        patch("builtins.input", side_effect=prompts + lookup),
        patch.object(InputUtils, "_terminal_line", return_value=answer) as terminal,
    ):
        assert main(dry_run=dry_run) == 0
        assert main() == 0
    output = capsys.readouterr().out
    assert "overwrite=false" in output and "02000000" not in output
    assert f"{staging.USER}. Direct fabric port roles: different." in output
    assert f"{staging.NEW}. Direct fabric port roles: matching." in output
    assert "Source overrides against direct lab roles: member matching, topology different." in output
    assert "member unavailable, topology unavailable." in output and "PRIVATE-OVERRIDE" not in output
    assert "PRIVATE-PORT" not in output and "xe-0/0/41" not in output
    assert "10.2.0.0/24 -> 172.20.2.0/24" in output
    assert f"{staging.FLOOR} -> {staging.USER}" in output
    assert terminal.call_count == int(not dry_run)
    if dry_run or answer != "CONFIRM":
        assert "Canceled" in output and "No saved build" in output
    else:
        assert output.count("Mist generated matching EVPN infrastructure") == 2
        assert output.count("This result does not verify port roles or connectivity.") == 2


def mapping_client(identifier: str, _email: str, directory: Path) -> WorkerClient:
    """Run the private worker against two matching switch models at each site."""
    command = [sys.executable, "-c", CHILD, str(directory), "map"]
    return WorkerClient(identifier, command=command, export_directory=directory)


def test_cli_device_map(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Check the exact peer direction without a confirmation or a write."""
    service = OperatorSessionService(OperatorSessionStore(), mapping_client, tmp_path)
    prompts = [*selected_prompts("1")[:2], "map", "1", "1", "2", "1", "1", "2:1,1:2"]
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=prompts),
        patch.object(InputUtils, "_terminal_line") as terminal,
    ):
        assert main() == 0
        output = capsys.readouterr().out
        assert f"Lab switch {staging.USER}: role border, pod 2, EVPN ID 7" in output
        assert "pods 3, 1" in output
        assert f"uplinks unavailable, downlinks {staging.NEW}, ESI-LAG none" in output
        assert f"uplinks {staging.USER}, downlinks unavailable" in output
        terminal.assert_not_called()


def router_client(identifier: str, _email: str, directory: Path) -> WorkerClient:
    """Keep the two explicit gateway projections in the real worker."""
    command = [sys.executable, "-c", CHILD, str(directory), "dual-routers"]
    return WorkerClient(identifier, command=command, export_directory=directory)


@pytest.mark.parametrize("answer", ["CONFIRM", "confirm", "dry-run"])
def test_cli_switch_profiles(tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: str) -> None:
    """Verify a single switch decision and recover its status under a second login."""
    service = OperatorSessionService(OperatorSessionStore(), dual_profile_client, tmp_path)
    prompts = selected_prompts("1,2,5")
    prompts[-5] = "1"
    lookup = [*prompts[:2], "profile-result", "1", "1", "2", "1", "1", "lab-floor-1"]
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""] * 2),
        patch("builtins.input", side_effect=[*prompts, *lookup]),
        patch.object(InputUtils, "_terminal_line", return_value=answer) as terminal,
    ):
        assert main(dry_run=answer == "dry-run") == 0
        assert main() == 0
    output = capsys.readouterr().out
    assert terminal.call_count == int(answer != "dry-run")
    assert f"Source switch {staging.FLOOR} -> new unattached switch profile lab-floor-1" in output
    assert "172.20.2.17" in output and "10.0.0.17" not in output and "lab-floor-2" not in output
    assert "172.20.1.17" not in output and "0200000000ab" not in output
    assert "Member 1 lab router ID: unmapped. Downlink addresses: 172.20.3.5/31, 172.20.3.8." in output
    assert f"Interface sources for {staging.FLOOR}: member." in output
    assert "192.0.2.9" not in output and "10.1.0.5" not in output
    assert "fd00:0:0:1::42" in output and "2001:db8:2::42" not in output
    assert ("Saved profile result for lab-floor-1: Created and verified" in output) == (answer == "CONFIRM")


@pytest.mark.parametrize("answer", ["CONFIRM", "confirm", "dry-run"])
@pytest.mark.parametrize("combined", [False, True])
def test_cli_profiles(tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: str, combined: bool) -> None:
    """Recover the second router from a different login without an assignment request."""
    service = OperatorSessionService(OperatorSessionStore(), router_client, tmp_path)
    prompts = selected_prompts("1,2,5,6,8" if combined else "1,5,6,8")
    last = "lab-floor-3" if combined else "lab-floor-2"
    lookup = [*prompts[:2], "profile-result", "1", "1", "2", "1", "1", last]
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""] * 2),
        patch("builtins.input", side_effect=[*prompts, *lookup]),
        patch.object(InputUtils, "_terminal_line", return_value=answer) as terminal,
    ):
        assert main(dry_run=answer == "dry-run") == 0
        assert main() == 0
    output = capsys.readouterr().out
    assert terminal.call_count == int(answer != "dry-run")
    assert "lab-floor-1" in output and f"Saved profile result for {last}" in output
    assert ("fd00:0:0:1::17" in output) == combined
    assert (f"Saved profile result for {last}: Created and verified" in output) == (answer == "CONFIRM")
    assert ("Created and verified" in output) == (answer == "CONFIRM")
    assert "172.20.4.12/26" in output and "PRIVATE-DEVICE" not in output
    assert "Prefix: 10.3.0.0/28 -> 172.20.4.64/28" in output and "Prefix: 10.4.0.0/28 -> 172.20.4.80/28" in output
    assert "172.20.4.73" in output and "172.20.4.89" in output and "10.3.0.9" not in output
    assert "fd00:0:0:1::61" in output and "fd00:0:0:1::62" in output and "2001:db8:1::6" not in output


@pytest.mark.parametrize("answer", ["CONFIRM", "confirm", "dry-run"])
def test_cli_site_profiles(tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: str) -> None:
    """Show one decision for all six objects and no prompt for a dry run."""
    service = OperatorSessionService(OperatorSessionStore(), router_client, tmp_path)
    prompts = selected_prompts("1,2,3,4,5,6,8")
    prompts.insert(-1, "site-profiles")
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=prompts),
        patch.object(InputUtils, "_terminal_line", return_value=answer) as terminal,
    ):
        assert main(dry_run=answer == "dry-run") == 0
    output = capsys.readouterr().out
    assert terminal.call_count == int(answer != "dry-run")
    assert "New site: lab-floor" in output and "lab-floor-3" in output
    assert "172.20.2.17" in output and "172.20.4.12/26" in output and "fd00:0:0:1::62" in output
    assert ("Profile 3: Created and verified" in output) == (answer == "CONFIRM")
    assert ("Created and verified the new site" in output) == (answer == "CONFIRM")


def test_cli_selected_site(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Use the selected address map for the new site without moving a selected device."""
    service = OperatorSessionService(OperatorSessionStore(), private_client, tmp_path)
    prompts = selected_prompts("1,3,4,5", dual_stack=False)
    prompts.insert(-1, "new-site")
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""]),
        patch("builtins.input", side_effect=prompts),
        patch.object(InputUtils, "_terminal_line", return_value="CONFIRM") as terminal,
    ):
        assert main() == 0
    output = capsys.readouterr().out
    assert output.count("Prefix: 10.1.0.0/24 -> 172.20.2.0/24") == 2
    assert "Source prefixes: selected fabric comparison." in output
    assert "New site: lab-floor" in output and "Created and verified the new site" in output
    terminal.assert_called_once()


@pytest.mark.parametrize("answer", ["CONFIRM", "confirm", "dry-run"])
def test_cli_new_site(tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: str) -> None:
    """Read the site outcome after a separate login without submitting a second creation."""
    service = OperatorSessionService(OperatorSessionStore(), private_client, tmp_path)
    location = ["1", "1", "2", "1", "1", "lab-floor"]
    clouds = [entry["host"] for entry in OperatorCloudCatalog.choices()]
    login = [str(clouds.index(workers.PINNED_CLOUD_HOST) + 1), "operator@example.invalid"]
    prompts = [*login, "new-site", *location, "auto", staging.POOL.pool, staging.POOL.protected]
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""] * 2),
        patch("builtins.input", side_effect=[*prompts, *login, "site-result", *location]),
        patch.object(InputUtils, "_terminal_line", return_value=answer) as terminal,
    ):
        assert main(dry_run=answer == "dry-run") == 0
        output = capsys.readouterr().out
        assert "Protected site: Test" in output and "New site: lab-floor" in output
        assert ("Created and verified the new site" if answer == "CONFIRM" else "Canceled") in output
        assert main() == 0
        saved = capsys.readouterr().out
        assert "Saved site result for lab-floor" in saved
        assert ("Created and verified the new site" if answer == "CONFIRM" else "No result exists") in saved
        assert terminal.call_count == int(answer != "dry-run")


def cli_failure(output: str) -> str:
    """Identify the failed stage without including private terminal output in the assertion."""
    reasons = (
        "The MSP login timed out.",
        "Mist did not verify MSP access.",
        "The private session failed.",
        "Check the MSP, both sites, the lab name, and the address fields.",
        "Campus operation interrupted.",
    )
    return next((reason for reason in reasons if reason in output), "The campus command failed without a known reason.")


@pytest.mark.parametrize("family", ["switch", "gateway", "pair"])
@pytest.mark.parametrize("answer", ["CONFIRM", " CONFIRM", "", "dry-run"])
def test_cli_switch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: str, family: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Only the final exact terminal prompt can submit. A new login reads the saved status."""
    caplog.set_level(logging.INFO, logger=WorkerClient.__module__)
    service = OperatorSessionService(OperatorSessionStore(), private_client, tmp_path)
    location = ["1", "1", "2", "1", "1", "lab-floor"]
    sources = "auto" if answer == "dry-run" else staging.POOL.sources
    inputs = [*location, sources, staging.POOL.pool, staging.POOL.protected]
    clouds = [entry["host"] for entry in OperatorCloudCatalog.choices()]
    login = [str(clouds.index(workers.PINNED_CLOUD_HOST) + 1), "operator@example.invalid"]
    lookup = "gateway-result" if family in ("gateway", "pair") else "result"
    prompts = [*login, family, *inputs, *login, lookup, *location]
    with (
        patch.object(CampusConsole, "service", return_value=service),
        patch("getpass.getpass", side_effect=[workers.GOOD_PASSWORD, ""] * 2),
        patch("builtins.input", side_effect=prompts),
        patch.object(InputUtils, "_terminal_line", return_value=answer) as terminal,
    ):
        review_status = main(dry_run=answer == "dry-run")
        output = capsys.readouterr().out
        assert review_status == 0, f"Review: {cli_failure(output)}"
        assert "172.20.1.0/24" in output and "Production" in output and "Another client" in output
        assert "The lab check covers reported direct assignments only." in output
        for kind in ("switch", "gateway") if family == "pair" else (family,):
            assert f"Create one unattached {kind} template: lab-floor" in output
            assert f"Direct source sites for the {kind} template: 1. Other sites without the field: 0." in output
        if family == "pair":
            assert "172.20.1.2" in output and "One can succeed without the other" in output
            if answer == "CONFIRM":
                assert "Switch: Created and verified" in output and "Gateway: Created and verified" in output
        if answer == "dry-run":
            origin = "switch and gateway templates" if family == "pair" else f"{family} template"
            assert f"Source prefixes: assigned {origin}." in output
            assert "Prefix: 10.0.0.0/24 -> 172.20.1.0/24" in output
        assert ("Created and verified" if answer == "CONFIRM" else "Canceled") in output
        if answer == "CONFIRM":
            assert output.index("Checking the source and lab before each submission.") < output.index(
                "Created and verified"
            )
            assert ("The switch runs first." in output) == (family == "pair")
        else:
            assert "Canceling the review without a creation request." in output
            assert "Checking the source and lab before each submission." not in output
        recovery_status = main()
        saved = capsys.readouterr().out
        assert recovery_status == 0, f"Recovery: {cli_failure(saved)}"
        kind = "gateway" if lookup == "gateway-result" else "switch"
        assert f"Reading the saved {kind} template result." in saved
        assert ("Created and verified" if answer == "CONFIRM" else "No result exists") in saved
        assert terminal.call_count == (0 if answer == "dry-run" else 1)
