"""Regression tests for runtime-dependent menu 91 and 195 portal answers."""

from __future__ import annotations

import builtins
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from src.foundation.support.utils.input_utils import InputUtils
from src.mist.resources.site.address_audit.audit_engine import AddressAuditEngine
from web_portal.menu_registry import build_static_menu_actions
from web_portal.services.input_hook import InputInterceptor, web_input_context
from web_portal.services.operation import OperationExecutor


def _build_executor() -> OperationExecutor:
    """Build the real portal executor without starting a Mist operation."""
    menu_actions = build_static_menu_actions()
    for menu_number in ("91", "195"):
        menu_actions[menu_number] = replace(menu_actions[menu_number], handler=lambda: None)
    return OperationExecutor(menu_actions, None, None, None)


def test_menu_195_controls_follow_current_files_and_prompt_contexts(monkeypatch, tmp_path: Path) -> None:
    """The browser sees current file choices and independent prompt names."""
    data_directory = tmp_path / "data"
    data_directory.mkdir()
    (data_directory / "primary.csv").write_text("serial,address\n", encoding="utf-8")
    (data_directory / "authority.tsv").write_text("serial\taddress\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BUSINESS_NAME", raising=False)
    executor = _build_executor()

    try:
        parameters = executor.get_operation_parameters("195")
    finally:
        executor.shutdown(0)

    controls = {parameter["name"]: parameter for parameter in parameters["parameters"]}
    assert set(controls) == {"primary_csv", "authority_csv", "business_name", "post_table_action", "write_back"}
    assert controls["primary_csv"]["answer_context"] == "address_audit_csv_pick"
    assert controls["authority_csv"]["answer_context"] == "address_audit_business_csv_pick"
    assert controls["business_name"]["answer_context"] == "address_audit_business_name"
    assert controls["post_table_action"]["answer_context"] == "address_audit_post_table"
    assert controls["write_back"]["default"] == "n"
    assert controls["write_back"]["options"] == [{"value": "n", "label": "No (use the CLI to write corrections)"}]


def test_menu_195_single_file_omits_primary_prompt_and_honors_environment(monkeypatch, tmp_path: Path) -> None:
    """One file auto-selects as primary, and a configured business name removes its prompt."""
    data_directory = tmp_path / "data"
    data_directory.mkdir()
    (data_directory / "primary.csv").write_text("serial,address\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BUSINESS_NAME", "Northwind")
    executor = _build_executor()

    try:
        parameters = executor.get_operation_parameters("195")
    finally:
        executor.shutdown(0)

    controls = {parameter["name"] for parameter in parameters["parameters"]}
    assert controls == {"authority_csv", "post_table_action", "write_back"}


@pytest.mark.parametrize("remaining", [0, 1, 2])
@pytest.mark.parametrize("selected", ["primary.csv", "authority.tsv"])
def test_menu_195_rejects_a_removed_queued_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, remaining: int, selected: str
) -> None:
    """Never substitute another input or retry an immutable browser answer."""
    monkeypatch.chdir(tmp_path)  # Keep the removal inside the private test directory.
    data = tmp_path / "data"
    data.mkdir()
    for name in ("primary.csv", "authority.tsv"):
        (data / name).touch()  # Both choices exist when the portal accepts the run.
    answers = {"address_audit_csv_pick": "file:primary.csv", "address_audit_business_csv_pick": "file:authority.tsv"}
    executor = _build_executor()
    try:
        normalized, error = executor._prepare_context_answers("195", {"input_context_answers": answers})
    finally:
        executor.shutdown(0)
    assert error is None and normalized is not None
    (data / selected).unlink()  # Change the candidates after validation but before the worker starts.
    if remaining == 0:
        next(data.iterdir()).unlink()
    if remaining == 2:
        (data / "replacement.csv").touch()
    _check_removed_choice(monkeypatch, normalized, selected)


def _check_removed_choice(monkeypatch: pytest.MonkeyPatch, answers: dict[str, str], selected: str) -> None:
    """Bound the read count so a regression cannot hang the test worker."""
    engine = AddressAuditEngine()
    read = InputUtils.safe_input  # Keep the real named-answer mechanism.
    prompts: list[str] = []  # Fail immediately if the worker retries an immutable answer.

    def bounded(prompt: str, *, context: str) -> str:
        """Read the real portal value at most once."""
        prompts.append(context)
        assert len(prompts) == 1
        return read(prompt, context=context)

    with web_input_context([], answers):
        monkeypatch.setattr(InputUtils, "safe_input", bounded)
        with pytest.raises(ValueError, match="no longer available") as error:
            if selected == "primary.csv":
                engine._select_csv_file()
            else:
                engine._select_business_csv_file(str(Path("data", "primary.csv")))
    assert selected not in str(error.value)  # Keep private file names out of the portal error.


def test_menu_195_preserves_an_automatic_choice_and_skip(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A new first file cannot shift a queued selection or the optional skip."""
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    primary = data / "primary.csv"
    primary.touch()
    executor = _build_executor()
    try:
        normalized, error = executor._prepare_context_answers("195", {})
    finally:
        executor.shutdown(0)
    assert error is None and normalized is not None
    (data / "another.csv").touch()  # This candidate sorts before the accepted primary file.
    engine = AddressAuditEngine()
    with web_input_context([], normalized):
        assert engine._select_csv_file() == str(Path("data", primary.name))
        assert engine._select_business_csv_file(str(primary)) is None


@pytest.fixture
def selected_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, str]:
    """Validate a named primary file and an explicit authority skip through the real portal."""
    monkeypatch.chdir(tmp_path)  # Keep file discovery and the cache inside this test.
    data = tmp_path / "data"
    data.mkdir()
    (data / "other.csv").touch()  # Put the selected file second in the list.
    (data / "primary.tsv").write_text("42\tSSR130\t100 Main St\tTown\tFL\t33000\n", encoding="utf-8")
    executor = _build_executor()
    try:
        answers = {"address_audit_csv_pick": "file:primary.tsv", "address_audit_business_csv_pick": ""}
        normalized, error = executor._prepare_context_answers("195", {"input_context_answers": answers})
    finally:
        executor.shutdown(0)
    assert error is None and normalized is not None
    return normalized


@pytest.mark.parametrize(("inventory_status", "site_status"), [(403, 403), (503, 503), (403, 200), (200, 503)])
def test_menu_195_rejects_refused_records_after_selection(
    monkeypatch: pytest.MonkeyPatch, selected_files: dict[str, str], inventory_status: int, site_status: int
) -> None:
    """Do not match a selected row from an error body that resembles a valid inventory."""
    sdk = Mock()
    orgs = sdk.api.v1.orgs
    devices = [{"serial": "42", "site_id": "x"}]  # The selected row would match an accepted reply.
    sites = [{"id": "x", "name": "Store", "address": "100 Main St", "city": "Town", "state": "FL"}]
    orgs.inventory.getOrgInventory.return_value = Mock(status_code=inventory_status, data=devices, next=None)
    orgs.sites.listOrgSites.return_value = Mock(status_code=site_status, data=sites, next=None)
    monkeypatch.setattr("src.mist.resources.site.address_audit.audit_engine.mistapi", sdk)
    renderer = Mock()
    renderer.prompt_post_table.return_value = "quit"  # Keep the run read-only.
    with web_input_context([], selected_files):
        AddressAuditEngine(renderer=renderer).run(None, "org", ui_geocode=False)
    orgs.inventory.getOrgInventory.assert_called_once_with(None, "org")
    orgs.sites.listOrgSites.assert_called_once_with(None, "org", limit=1000)
    sdk.get_next.assert_not_called()
    sdk.api.v1.sites.setting.getSiteSetting.assert_not_called()  # Neither partial reply can identify a site.
    (row,) = renderer.render.call_args.args[0]
    assert (row.address_row.serial, row.issue_type, row.resolver_result) == ("42", "UNMATCHED", None)


def test_menu_195_has_no_controls_when_no_file_exists(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An empty form cannot schedule a worker without a primary selection."""
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.chdir(tmp_path)
    executor = _build_executor()
    submit = Mock()  # Capture unexpected work without allowing the worker to run.
    monkeypatch.setattr(executor._pool, "submit", submit)

    try:
        parameters = executor.get_operation_parameters("195")
        result = executor.start_operation("195", {"input_context_answers": {}})
        (data / "late.csv").touch()  # A later arrival must require a new submission.
    finally:
        executor.shutdown(0)

    assert parameters["parameters"] == []
    assert result == {"error": "No CSV/TSV files found in data/. Add an address file and retry."}
    assert executor._runs == {}
    submit.assert_not_called()


def test_menu_195_rejects_missing_required_context_before_start(monkeypatch, tmp_path: Path) -> None:
    """Missing required file selection fails before a worker can run."""
    data_directory = tmp_path / "data"
    data_directory.mkdir()
    (data_directory / "primary.csv").write_text("serial,address\n", encoding="utf-8")
    (data_directory / "authority.csv").write_text("serial,address\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BUSINESS_NAME", raising=False)
    executor = _build_executor()
    executor._execute_operation = lambda *args: None

    try:
        result = executor.start_operation("195", {"input_context_answers": {}})
    finally:
        executor.shutdown(0)

    assert result == {"error": "Required answer missing: address_audit_csv_pick"}


def test_menu_195_rejects_none_context_answers_before_start(monkeypatch, tmp_path: Path) -> None:
    """A null answer object cannot start an operation."""
    data_directory = tmp_path / "data"
    data_directory.mkdir()
    (data_directory / "primary.csv").write_text("serial,address\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    executor = _build_executor()
    executor._execute_operation = lambda *args: pytest.fail("The operation must not start.")

    try:
        result = executor.start_operation("195", {"input_context_answers": None})
    finally:
        executor.shutdown(0)

    assert result == {"error": "Prompt answers must be an object"}


def test_menu_195_rejects_a_stale_file_choice_before_start(monkeypatch, tmp_path: Path) -> None:
    """A file removed after the form loads cannot reach the operation."""
    data_directory = tmp_path / "data"
    data_directory.mkdir()
    (data_directory / "primary.csv").write_text("serial,address\n", encoding="utf-8")
    (data_directory / "authority.csv").write_text("serial,address\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BUSINESS_NAME", raising=False)
    executor = _build_executor()
    executor._execute_operation = lambda *args: None

    try:
        result = executor.start_operation(
            "195",
            {
                "input_context_answers": {
                    "address_audit_csv_pick": "file:missing.csv",
                    "address_audit_business_csv_pick": "",
                    "address_audit_business_name": "",
                    "address_audit_post_table": "q",
                    "address_audit_writeback_gate": "n",
                }
            },
        )
    finally:
        executor.shutdown(0)

    assert result == {"error": "Invalid answer for address_audit_csv_pick"}


def test_menu_195_defaults_an_omitted_writeback_answer_to_no(monkeypatch, tmp_path: Path) -> None:
    """An omitted conditional write-back choice is normalized to the safe default."""
    data_directory = tmp_path / "data"
    data_directory.mkdir()
    (data_directory / "primary.csv").write_text("serial,address\n", encoding="utf-8")
    (data_directory / "authority.csv").write_text("serial,address\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BUSINESS_NAME", raising=False)
    executor = _build_executor()

    try:
        normalized, error = executor._prepare_context_answers(
            "195",
            {
                "input_context_answers": {
                    "address_audit_csv_pick": "file:primary.csv",
                    "address_audit_business_csv_pick": "",
                    "address_audit_business_name": "",
                    "address_audit_post_table": "q",
                }
            },
        )
    finally:
        executor.shutdown(0)

    assert error is None
    assert normalized["address_audit_writeback_gate"] == "n"


@pytest.mark.parametrize("answer", ["y", "yes", "Y", "YES", " y "])
def test_menu_195_rejects_affirmative_writeback_before_start(monkeypatch, tmp_path: Path, answer: str) -> None:
    """A stale or modified portal form cannot authorize a site write."""
    data_directory = tmp_path / "data"
    data_directory.mkdir()
    (data_directory / "primary.csv").write_text("serial,address\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    executor = _build_executor()
    submit = Mock(side_effect=AssertionError("An affirmative request must not start a worker."))
    monkeypatch.setattr(executor._pool, "submit", submit)

    try:
        result = executor.start_operation("195", {"input_context_answers": {"address_audit_writeback_gate": answer}})
    finally:
        executor.shutdown(0)

    assert result == {"error": "Invalid answer for address_audit_writeback_gate"}
    assert executor._runs == {}
    submit.assert_not_called()


def test_context_answers_do_not_shift_when_a_prompt_is_skipped(monkeypatch) -> None:
    """An answer for a later prompt stays tied to its named input context."""
    monkeypatch.setattr(builtins, "input", InputInterceptor._patched_input)
    with web_input_context(
        [],
        context_answers={
            "address_audit_business_csv_pick": "",
            "address_audit_business_name": "Northwind",
            "address_audit_post_table": "q",
        },
    ):
        authority_file = InputUtils.safe_input("Authority file: ", context="address_audit_business_csv_pick")
        business_name = InputUtils.safe_input("Business name: ", context="address_audit_business_name")
        post_table = InputUtils.safe_input("Save or quit: ", context="address_audit_post_table")

    assert authority_file == ""
    assert business_name == "Northwind"
    assert post_table == "q"


def test_none_context_map_preserves_cli_input(monkeypatch) -> None:
    """An absent context map keeps the existing positional input path."""
    monkeypatch.setattr(builtins, "input", lambda prompt: "cli answer")

    with web_input_context([], context_answers=None):
        answer = InputUtils.safe_input("Prompt: ", context="manufacturer_report_selection")

    assert answer == "cli answer"


def test_context_only_answers_do_not_consume_another_queue_on_missing_context(monkeypatch) -> None:
    """A missing named answer fails without reading or clearing a positional queue."""
    monkeypatch.setattr(builtins, "input", InputInterceptor._patched_input)
    InputInterceptor.set_queue(["another operation answer"])

    try:
        with pytest.raises(EOFError, match="No browser answer supplied"):
            with web_input_context([], context_answers={"known_prompt": "browser answer"}):
                InputUtils.safe_input("Prompt: ", context="unknown_prompt")

        answer = InputInterceptor._patched_input("Positional prompt: ")
    finally:
        InputInterceptor.clear_queue()

    assert answer == "another operation answer"
