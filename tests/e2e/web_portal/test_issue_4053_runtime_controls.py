"""Browser regression tests for menu 91 and menu 195 runtime controls."""

from __future__ import annotations

import csv
import json
import logging
import re
import socket
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

pytest.importorskip("playwright", reason="playwright is absent, so no browser test can run")

logger = logging.getLogger(__name__)
READY_TIMEOUT_MS = 15000


def test_menu_195_real_routes_refuse_affirmative_writeback(client: Any, monkeypatch: Any, tmp_path: Path) -> None:
    """The parameter and run endpoints keep portal address corrections read-only."""
    from web_portal.menu_registry import build_static_menu_actions
    from web_portal.services.operation import OperationExecutor

    data_directory = tmp_path / "data"
    data_directory.mkdir()
    (data_directory / "primary.csv").write_text("serial,address\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    handler = Mock(side_effect=AssertionError("An affirmative request must not run menu 195."))
    menu_actions = build_static_menu_actions()
    menu_actions["195"] = replace(menu_actions["195"], handler=handler)
    executor = OperationExecutor(menu_actions, None, None, None)
    monkeypatch.setitem(client.application.config, "OPERATION_EXECUTOR", executor)

    try:
        parameters = client.get("/api/operations/parameters/195").get_json()["parameters"]
        control = next(parameter for parameter in parameters if parameter["name"] == "write_back")
        csrf_token = re.findall(
            r'<meta name="csrf-token" content="([^"]+)">', client.get("/operations").get_data(as_text=True)
        )[0]
        response = client.post(
            "/api/operations/run",
            json={"menu_number": "195", "parameters": {"input_context_answers": {control["answer_context"]: "y"}}},
            headers={"X-CSRFToken": csrf_token},
        )
    finally:
        executor.shutdown(0)

    assert control["default"] == "n"
    assert control["options"] == [{"value": "n", "label": "No (use the CLI to write corrections)"}]
    assert response.status_code == 400
    assert response.get_json() == {"error": "Invalid answer for address_audit_writeback_gate"}
    assert executor._runs == {}
    handler.assert_not_called()


def _queued_audit(monkeypatch: pytest.MonkeyPatch, primary: Path, change: str) -> dict[str, Any]:
    """Run the real portal worker with a controlled scheduling boundary."""
    from src.mist.resources.site.address_audit.audit_engine import AddressAuditEngine
    from web_portal.menu_registry import build_static_menu_actions
    from web_portal.services.operation import OperationExecutor

    actions = build_static_menu_actions()
    engine = AddressAuditEngine()
    reads = Mock(side_effect=AssertionError("Rejected files must not reach Mist."))
    if change != "save":  # Successful runs use the simulated SDK, not a replacement inventory loader.
        monkeypatch.setattr(engine, "_load_mist_data", reads)
    actions["195"] = replace(actions["195"], handler=lambda: engine.run(None, "org", ui_geocode=False))
    executor = OperationExecutor(actions, None, None, None)
    submit = Mock(return_value=None)  # Hold the submitted work until the file changes.
    monkeypatch.setattr(executor._pool, "submit", submit)
    try:
        pending = executor.start_operation("195", {"input_context_answers": _file_answers(primary, change)})
        assert pending["status"] == "pending"
        worker, run, parameters = submit.call_args.args
        if change != "save":  # Leave both submitted files intact for a successful run.
            _change_input(monkeypatch, primary, change)
        worker(run, parameters)  # Include real logger capture and the terminal run state.
        reads.assert_not_called()
        status = executor.get_run_status(pending["run_id"])
        assert status is not None
        return status
    finally:
        executor.shutdown(0)


def _file_answers(primary: Path, change: str) -> dict[str, str]:
    """Keep the sole choice automatic unless the operator also selects a reference."""
    if change in {"replace", "primary_read"}:
        return {}
    authority = primary.with_name("reference.csv")
    authority.touch()
    return {
        "address_audit_csv_pick": f"file:{primary.name}",
        "address_audit_business_csv_pick": f"file:{authority.name}",
        "address_audit_post_table": "1",
    }


def _change_input(monkeypatch: pytest.MonkeyPatch, primary: Path, change: str) -> None:
    """Change the selection while queued or simulate a lost read permission after enumeration."""
    if change == "replace":
        primary.rename(primary.with_name("replacement.tsv"))
    elif change == "remove":
        primary.with_name("reference.csv").unlink()
    else:
        reader = "csv_ingester" if change == "primary_read" else "business_authority_ingester"
        name = primary.name if change == "primary_read" else "reference.csv"
        denied = Mock(side_effect=PermissionError(13, "Read refused", name))  # Include the private name in the error.
        monkeypatch.setattr(f"src.mist.resources.site.address_audit.{reader}.open", denied, raising=False)


@pytest.mark.parametrize("change", ["replace", "remove", "primary_read", "authority_read"])
def test_portal_inputs_stay_private_after_submission(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture, change: str
) -> None:
    """Neither a lost choice nor an operating system error may expose the inputs."""
    caplog.set_level(logging.DEBUG)  # Include messages that the portal sends to its debug panel.
    monkeypatch.chdir(tmp_path)  # Keep file discovery independent of operator data.
    data = tmp_path / "data"
    data.mkdir()
    primary = data / "original.tsv"
    primary.write_text("42\tSSR130\t100 Main St\tTown\tFL\t33000\nprivate-row\n", encoding="utf-8")
    status = _queued_audit(monkeypatch, primary, change)
    assert status["status"] == "failed"
    reason = "Cannot read" if change.endswith("_read") else "no longer available"
    assert reason in status["error_message"]
    for private in ("original.tsv", "replacement.tsv", "reference.csv", "private-row"):
        assert private not in str(status) and private not in caplog.text
    assert status["output_files"] == []  # A rejected input must not produce a comparison.


@pytest.mark.parametrize("assigned", [False, True])
def test_saved_audit_keeps_matches_private(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, assigned: bool
) -> None:
    """The CSV retains private evidence that the worker must not send to the log panel."""
    caplog.set_level(logging.DEBUG)  # Include diagnostic messages outside the portal filter.
    monkeypatch.chdir(tmp_path)
    primary = tmp_path / "data" / "private.tsv"
    primary.parent.mkdir()
    rows = "4200123\tSSR130\t100 Main St\tTown\tFL\t33000\n4200124\tSSR130\t\tTown\tFL\t33000\n"
    primary.write_text(rows + "private-row\n", encoding="utf-8")
    authority = "Name,Address,Space #,City,State,Zip\nPrivate store,100 Main St,Suite 101,Town,FL,33000\n"
    primary.with_name("reference.csv").write_text(authority, encoding="utf-8")
    lookup = _private_audit_services(monkeypatch, assigned)
    status = _queued_audit(monkeypatch, primary, "save")
    assert status["status"] == "completed"
    (report,) = primary.parent.glob("address_audit_*.csv")  # Require exactly one saved comparison.
    with report.open(encoding="utf-8", newline="") as stream:
        first, blank = csv.DictReader(stream)
    assert "100 Main St" in first["CSV Address"] and blank["Issue Type"] == "UNMATCHED"
    assert first["Issue Type"] == ("MISSING_SUITE" if assigned else "UNMATCHED")
    assert lookup.call_count == (2 if assigned else 0)  # Only a matched row can invoke street validation.
    for private in (
        "private.tsv",
        "reference.csv",
        "private-row",
        "4200123",
        "4200124",
        "100 Main St",
        "Private store",
        "site-private",
    ):
        assert private not in str(status) and private not in caplog.text


def _private_audit_services(monkeypatch: pytest.MonkeyPatch, assigned: bool) -> Mock:
    """Use synthetic data at both network boundaries while retaining the real matcher and resolver."""
    from src.foundation.support.utils.address_utils import NominatimValidator
    from src.mist.resources.site.address_audit import audit_engine

    sdk = Mock()
    api = sdk.api.v1
    devices = [{"serial": "4200123", "site_id": "site-private"}] if assigned else []
    sites = [{"id": "site-private", "name": "Private store", "address": "100 Main St"}] if assigned else []
    api.orgs.inventory.getOrgInventory.return_value = Mock(status_code=200, data=devices, next=None)
    api.orgs.sites.listOrgSites.return_value = Mock(status_code=200, data=sites, next=None)
    api.sites.setting.getSiteSetting.return_value = Mock(
        status_code=200, data={"vars": {"snmp_location": "100 Main St"}}
    )
    monkeypatch.setattr(audit_engine, "mistapi", sdk)
    monkeypatch.setenv("ADDRESS_AUDIT_GEOCODE", "off")
    monkeypatch.setattr(NominatimValidator, "RATE_LIMIT_DELAY", 0)
    response = Mock(status_code=200, content=b"[]")
    response.json.return_value = []
    lookup = Mock(return_value=response)
    monkeypatch.setattr("requests.get", lookup)
    return lookup


@pytest.fixture(scope="module")
def issue_4053_portal_url(flask_app: Any) -> Iterator[str]:
    """Serve the portal application for one browser test module."""
    from werkzeug.serving import make_server

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    server = make_server("127.0.0.1", port, flask_app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    logger.info("Starting the issue #4053 test server on port %d", port)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        logger.info("Stopping the issue #4053 test server on port %d", port)
        server.shutdown()
        thread.join(timeout=10)


def test_runtime_controls_have_stable_ids_and_context_answers(page: Any, issue_4053_portal_url: str) -> None:
    """The browser collects menu answers by prompt context rather than position."""
    page.set_viewport_size({"width": 1024, "height": 768})
    page.goto(f"{issue_4053_portal_url}/operations", wait_until="networkidle", timeout=READY_TIMEOUT_MS)
    page.route("**/api/operations/parameters/*", _provide_issue_4053_parameters)
    page.route(
        "**/api/operations/run",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"error": "The test intercepted this operation."}),
        ),
    )

    for menu_number, parameters in _menu_parameters().items():
        operation = page.locator(f'.op-item[data-menu="{menu_number}"]')
        assert operation.count() == 1, f"Menu {menu_number} is absent from the operations list."
        operation.evaluate("element => element.click()")
        for parameter in parameters:
            control = page.locator(f'[data-testid="param-{parameter["name"]}"]')
            control.wait_for(state="attached", timeout=READY_TIMEOUT_MS)
            assert control.count() == 1, f"Menu {menu_number} lacks a stable control for {parameter["name"]}."
        if menu_number == "91":
            page.locator('[data-testid="param-manufacturer"]').fill("Arista")
        else:
            page.locator('[data-testid="param-primary_csv"]').select_option("file:primary.csv")
        answers = page.evaluate("collectInputContextAnswers()")
        if menu_number == "91":
            assert answers == {"manufacturer_report_selection": "Arista"}
        else:
            assert answers["address_audit_post_table"] == "q"
            assert answers["address_audit_writeback_gate"] == "n"
            assert page.locator('[data-testid="param-write_back"] option[value="y"]').count() == 0
        with page.expect_request("**/api/operations/run") as request_info:
            page.locator("#runBtn").click()
        payload = json.loads(request_info.value.post_data or "{}")
        assert "input_answers" not in payload.get("parameters", {})
        assert payload["parameters"]["input_context_answers"] == answers


def _menu_parameters() -> dict[str, list[dict[str, Any]]]:
    """Return the menu controls used by the browser contract."""
    return {
        "91": [
            {
                "name": "manufacturer",
                "label": "Manufacturer",
                "param_type": "text",
                "required": False,
                "default": "",
                "answer_context": "manufacturer_report_selection",
            }
        ],
        "195": [
            {
                "name": "primary_csv",
                "label": "Primary CSV",
                "param_type": "choice",
                "required": True,
                "options": [{"value": "file:primary.csv", "label": "primary.csv"}],
                "answer_context": "address_audit_csv_pick",
            },
            {
                "name": "authority_csv",
                "label": "Authority CSV",
                "param_type": "choice",
                "required": False,
                "options": [{"value": "", "label": "Skip"}],
                "answer_context": "address_audit_business_csv_pick",
            },
            {
                "name": "business_name",
                "label": "Business name",
                "param_type": "text",
                "required": False,
                "default": "",
                "answer_context": "address_audit_business_name",
            },
            {
                "name": "post_table_action",
                "label": "After the audit",
                "param_type": "choice",
                "required": True,
                "default": "q",
                "options": [
                    {"value": "1", "label": "Save report"},
                    {"value": "q", "label": "Quit"},
                ],
                "answer_context": "address_audit_post_table",
            },
            {
                "name": "write_back",
                "label": "Write corrections to Mist",
                "param_type": "choice",
                "required": True,
                "default": "n",
                "options": [
                    {"value": "n", "label": "No (use the CLI to write corrections)"},
                ],
                "answer_context": "address_audit_writeback_gate",
            },
        ],
    }


def _provide_issue_4053_parameters(route: Any) -> None:
    """Return mocked parameter data without contacting Mist."""
    menu_number = route.request.url.rsplit("/", maxsplit=1)[-1]
    route.fulfill(
        status=200,
        content_type="application/json",
        body=json.dumps(
            {
                "menu_number": menu_number,
                "description": f"Operation {menu_number}",
                "category": "interactive_safe",
                "parameters": _menu_parameters()[menu_number],
            }
        ),
    )
