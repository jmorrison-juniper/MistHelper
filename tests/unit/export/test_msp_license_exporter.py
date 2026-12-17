"""Tests for ``MSPLicenseExporter``, the menu 238 entry point (issue #1260).

Why:
    The exporter owns one prompt, one Mist API call, two row builders, and two
    writes. Each part holds a guard that keeps the menu alive when the MSP has
    no license, when the body is malformed, or when the network fails. This
    module covers every one of those paths. Every Mist call is mocked, so no
    test reaches the live cloud.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import mistapi
import pytest

from src.foundation.support.refactors.endpoint_primary_key_strategies import ENDPOINT_PRIMARY_KEY_STRATEGIES
from src.foundation.support.utils.input_utils import InputUtils
from src.operations.exporting.export.msp_license_exporter import MSPLicenseExporter

# One realistic body, trimmed to the fields the exporter reads.
_PAYLOAD: dict[str, Any] = {
    "entitled": {"SUB-MAN": 10, "SUB-VNA": 4},
    "fully_loaded": {"SUB-MAN": 12},
    "summary": {"SUB-MAN": 7},
    "usages": {"SUB-MAN": 3},
    "licenses": [
        {"id": "lic-1", "org_id": "org-1", "subscription_id": "MAN-1", "type": "SUB-MAN", "quantity": 10},
        {"id": "lic-2", "org_id": "org-2", "subscription_id": "VNA-1", "type": "SUB-VNA", "quantity": 4},
    ],
    "amendments": [
        {"id": "amd-1", "subscription_id": "MAN-1", "type": "SUB-MAN", "quantity": -1},
    ],
}


@pytest.fixture
def fake_mh() -> Any:
    """Return a MistHelper stand-in holding every collaborator the exporter reads.

    Why:
        The exporter resolves ``apisession``, ``InputUtils``, and ``DataExporter``
        through a lazy ``SourceDependencyResolver`` call. One stub
        covers all three and records what the exporter wrote.
    """
    module = MagicMock()  # WHY: a MagicMock auto-creates each attribute the exporter reads.
    module.apisession = MagicMock()  # WHY: the SDK call receives this as its first argument.
    module.msp_privileges = []  # WHY: an empty cached grant list exercises the manual-ID fallback.
    return module  # WHY: the exporter receives one stand-in for every resolved dependency.


def _answer_prompts(answers: dict[str, str]) -> MagicMock:
    """Answer each operator prompt by its context name and fail on any other prompt.

    Why:
        Menu 238 asks the mode question first and the MSP picker second. Answering
        by context keeps each test on the prompt it targets and reports a stray prompt.
    """

    def respond(_prompt: str, *_args: Any, **keywords: Any) -> str:
        """Return the scripted answer for the prompt context, or fail the test."""
        context = keywords.get("context")  # The exporter names each prompt context.
        if context not in answers:  # A prompt that the test did not script is a failure.
            raise AssertionError(f"unexpected operator prompt: {context}")
        return answers[context]

    return MagicMock(side_effect=respond)


class TestFetch:
    """Cover ``_fetch``, which owns the SDK call and normalizes the body."""

    def test_passes_the_session_and_the_identifier_positionally(self, fake_mh: Any) -> None:
        """The SDK contract is exactly two positional arguments, session first."""
        sdk_callable = MagicMock(return_value=MagicMock(data=_PAYLOAD))  # WHY: stand in for the SDK function.
        with (  # Keep the session and SDK boundaries under test control.
            patch(  # Provide cached session state without using the active application.
                "src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver",
                fake_mh,
            ),
            patch.object(mistapi.api.v1.msps.licenses, "listMspLicenses", sdk_callable),  # Stub the Mist SDK call.
        ):
            assert MSPLicenseExporter._MSPLicenseSource._fetch("msp-1") == _PAYLOAD  # Check the normalized body.
        sdk_callable.assert_called_once_with(fake_mh.apisession, "msp-1")  # Check the SDK argument order.

    @pytest.mark.parametrize("body", [None, [], "unexpected"])
    def test_returns_an_empty_dict_for_a_non_dict_body(self, fake_mh: Any, body: Any) -> None:
        """A null body or a list body means the MSP holds no license record."""
        sdk_callable = MagicMock(return_value=MagicMock(data=body))  # WHY: drive the non-dict guard.
        with (  # Keep the session and SDK boundaries under test control.
            patch(  # Provide cached session state without using the active application.
                "src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver",
                fake_mh,
            ),
            patch.object(mistapi.api.v1.msps.licenses, "listMspLicenses", sdk_callable),  # Stub the Mist SDK call.
        ):
            assert MSPLicenseExporter._MSPLicenseSource._fetch("msp-1") == {}  # Normalize non-dictionary bodies.


class TestBuildSummaryRow:
    """Cover ``_build_summary_row``, which keeps the counters and drops the arrays."""

    def test_leads_with_the_msp_id_primary_key(self) -> None:
        """``msp_id`` is the declared primary key, so every row must carry it."""
        row = MSPLicenseExporter._build_summary_row("msp-1", _PAYLOAD)  # WHY: run the happy path.
        assert row["msp_id"] == "msp-1"

    def test_flattens_each_counter_map_into_columns(self) -> None:
        """A counter map must become one column for each license type."""
        row = MSPLicenseExporter._build_summary_row("msp-1", _PAYLOAD)  # WHY: run the happy path.
        assert row["entitled_SUB-MAN"] == 10  # WHY: the flatten helper joins the keys with an underscore.
        assert row["usages_SUB-MAN"] == 3

    def test_drops_the_record_arrays(self) -> None:
        """The detail file owns the arrays, so the summary row must not repeat them."""
        row = MSPLicenseExporter._build_summary_row("msp-1", _PAYLOAD)  # WHY: run the happy path.
        assert not [key for key in row if key.startswith(("licenses", "amendments"))]


class TestBuildDetailRows:
    """Cover ``_build_detail_rows``, which merges two arrays into one row set."""

    def test_emits_one_row_for_each_subscription_and_amendment(self) -> None:
        """Two subscriptions and one amendment must produce three rows."""
        rows = MSPLicenseExporter._build_detail_rows("msp-1", _PAYLOAD)  # WHY: run the happy path.
        assert len(rows) == 3

    def test_tags_each_row_with_its_record_type_and_msp(self) -> None:
        """The ``record_type`` column is what separates the two kinds in one table."""
        rows = MSPLicenseExporter._build_detail_rows("msp-1", _PAYLOAD)  # WHY: run the happy path.
        assert [row["record_type"] for row in rows] == ["license", "license", "amendment"]
        assert {row["msp_id"] for row in rows} == {"msp-1"}

    def test_keeps_the_record_id_as_the_primary_key(self) -> None:
        """``id`` is the declared primary key, so a repeat run must upsert."""
        rows = MSPLicenseExporter._build_detail_rows("msp-1", _PAYLOAD)  # WHY: run the happy path.
        assert [row["id"] for row in rows] == ["lic-1", "lic-2", "amd-1"]

    def test_returns_no_row_for_an_empty_payload(self) -> None:
        """An MSP with no license is legitimate and must not raise."""
        assert MSPLicenseExporter._build_detail_rows("msp-1", {}) == []

    def test_skips_a_non_list_array_field(self, caplog: Any) -> None:
        """A malformed body must be reported, not raised into the menu loop."""
        caplog.set_level("WARNING")  # WHY: the guard reports the malformed field at WARNING level.
        rows = MSPLicenseExporter._build_detail_rows("msp-1", {"licenses": {"id": "lic-1"}})
        assert rows == []
        assert "non-list licenses field" in caplog.text

    def test_skips_a_non_dict_entry(self, caplog: Any) -> None:
        """One bad entry must not discard the entries beside it."""
        caplog.set_level("WARNING")  # WHY: the guard reports the skipped entry at WARNING level.
        rows = MSPLicenseExporter._build_detail_rows("msp-1", {"licenses": ["oops", {"id": "lic-1"}]})
        assert [row["id"] for row in rows] == ["lic-1"]
        assert "non-dict entry" in caplog.text


class TestPersist:
    """Cover ``_persist``, which owns the write and the empty-result notice."""

    def test_writes_nothing_when_there_is_no_row(self, fake_mh: Any) -> None:
        """An empty result must report plainly instead of writing an empty file."""
        with patch("src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver", fake_mh):
            MSPLicenseExporter._persist([], "x.csv", "listMspLicenses", "license summary")
        fake_mh.DataExporter.write_with_format_selection.assert_not_called()

    def test_routes_the_write_through_the_declared_api_function_name(self, fake_mh: Any) -> None:
        """The api_function_name is what selects the primary-key strategy."""
        with patch("src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver", fake_mh):
            MSPLicenseExporter._persist([{"msp_id": "msp-1"}], "x.csv", "listMspLicenses", "license summary")
        _, kwargs = fake_mh.DataExporter.write_with_format_selection.call_args  # WHY: read the routing key.
        assert kwargs["api_function_name"] == "listMspLicenses"


class TestLicensesEntryPoint:
    """Cover ``licenses``, the menu 238 entry point."""

    @pytest.mark.parametrize(
        "selection",
        [
            None,  # WHY: no cached grants use the existing manual prompt.
            "",  # WHY: blank input cancels a numbered choice.
            "q",  # WHY: q cancels without reaching the SDK.
            "99",  # WHY: an out-of-range choice must abort.
            "invalid",  # WHY: a non-number must abort.
        ],
    )
    def test_aborts_before_any_api_call_when_the_operator_declines(self, fake_mh: Any, selection: str | None) -> None:
        """A missing identifier, a cancel, or an invalid choice must stop safely."""
        fake_mh.msp_privileges = (  # WHY: only selection inputs need cached grants.
            []  # WHY: None selects the existing manual-ID prompt.
            if selection is None
            else [  # WHY: other inputs exercise the numbered grant picker.
                {"msp_id": "msp-one", "msp_name": "One", "role": "admin"},  # WHY: first option is valid.
                {"msp_id": "msp-two", "msp_name": "Two", "role": "read"},  # WHY: second option is valid.
            ]
        )
        sdk_callable = MagicMock()  # WHY: assert the SDK is never reached.
        answers = {"msp_license.mode": "1"}  # WHY: the default MSP export answers the mode question first.
        if selection is not None:  # WHY: a grant picker answer comes after the mode answer.
            answers["input_utils.msp_id"] = selection
        with (  # Isolate the cache, input, and SDK dependencies.
            patch(  # Provide session state without using the active application.
                "src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver",
                fake_mh,
            ),
            patch.object(InputUtils, "safe_input", _answer_prompts(answers)),  # Script the mode and picker prompts.
            patch.object(InputUtils, "prompt_msp_id", return_value=None),  # WHY: the manual fallback declines.
            patch.object(mistapi.api.v1.msps.licenses, "listMspLicenses", sdk_callable),  # Stub the Mist SDK call.
        ):
            MSPLicenseExporter.licenses()  # WHY: exercise the menu path with safe input.
        sdk_callable.assert_not_called()  # WHY: invalid or cancelled selection must stop before Mist.
        fake_mh.DataExporter.write_with_format_selection.assert_not_called()  # WHY: aborted selection writes nothing.

    def test_writes_a_summary_file_and_a_detail_file(self, fake_mh: Any) -> None:
        """One API call must produce exactly two writes with distinct names."""
        fake_mh.msp_privileges = [  # WHY: one cached grant must avoid a raw-ID prompt.
            {"msp_id": "msp-1", "msp_name": "MSP One", "role": "admin"},  # WHY: provide one selectable MSP.
        ]
        fetch = MagicMock(return_value=_PAYLOAD)  # WHY: keep the test independent of the Mist Cloud.
        with (  # Isolate the cached grant and SDK dependencies.
            patch(  # Provide session state without using the active application.
                "src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver",
                fake_mh,
            ),
            patch.object(InputUtils, "safe_input", _answer_prompts({"msp_license.mode": "1"})),  # Default MSP path.
            patch.object(  # WHY: fail the test if the single-grant path asks for an ID.
                InputUtils,
                "prompt_msp_id",
                side_effect=AssertionError("single MSP selection must not prompt for an ID"),
            ) as manual_prompt,
            patch.object(MSPLicenseExporter._MSPLicenseSource, "_fetch", fetch),  # Return controlled license data.
        ):
            MSPLicenseExporter.licenses()  # WHY: run the single-grant export path.
        fetch.assert_called_once_with("msp-1")  # WHY: use the only cached grant.
        manual_prompt.assert_not_called()  # WHY: one grant removes the need to type an ID.
        written = [  # WHY: the selected MSP ID still names both output files.
            call.args[1] for call in fake_mh.DataExporter.write_with_format_selection.call_args_list
        ]
        assert written == ["MSPLicenses_msp-1_summary.csv", "MSPLicenses_msp-1_details.csv"]  # WHY: preserve filenames.

    @pytest.mark.parametrize(
        "selection_case",
        [
            ("2", "msp-two"),  # WHY: cover the numbered CLI choice.
            ("msp-two", "msp-two"),  # WHY: cover the portal's exact-ID answer.
        ],
        ids=("numbered-choice", "portal-id"),  # WHY: keep test cases readable in pytest output.
    )
    def test_selects_unique_grants_by_number_or_portal_id(
        self, fake_mh: Any, caplog: Any, capsys: Any, selection_case: tuple[str, str]
    ) -> None:
        """The picker displays unique MSP labels and accepts the portal's ID."""
        selection, expected_msp_id = selection_case  # WHY: use one named case for the two input values.
        secret_marker = "test-token-redaction-marker"  # WHY: use a fake value to test secret isolation.
        fake_mh.apisession._apitoken = secret_marker  # WHY: model the active SDK session token.
        fake_mh.msp_privileges = [  # WHY: include duplicate, incomplete, and named grant records.
            {  # WHY: attach a fake token to verify that grant details do not leak.
                "msp_id": "msp-one",
                "msp_name": "North MSP",
                "role": "admin",
                "api_token": secret_marker,
            },
            {"msp_id": "msp-two", "role": "read"},  # WHY: the missing name needs a safe fallback label.
            {"msp_id": "msp-two", "msp_name": "Duplicate MSP", "role": "write"},  # WHY: do not show it twice.
            {"msp_name": "Invalid MSP", "role": "admin"},  # WHY: omit a grant without an MSP ID.
        ]
        caplog.set_level("INFO")  # WHY: the operator-facing list uses info-level records.
        fetch = MagicMock(return_value=_PAYLOAD)  # WHY: keep the test independent of the Mist Cloud.
        with (  # Isolate session state, operator input, and Mist API boundaries.
            patch(  # Provide cached grants without using the active application.
                "src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver",
                fake_mh,
            ),
            patch.object(  # Answer the mode question with the default MSP export and the picker with the choice.
                InputUtils,
                "safe_input",
                _answer_prompts({"msp_license.mode": "1", "input_utils.msp_id": selection}),
            ) as selection_prompt,
            patch.object(  # Fail if the cached grant path requests a manual ID.
                InputUtils,
                "prompt_msp_id",
                side_effect=AssertionError("cached MSP grants must not prompt for an ID"),
            ),
            patch.object(MSPLicenseExporter._MSPLicenseSource, "_fetch", fetch),  # Return controlled license data.
            patch("mistapi.api.v1.self.self.getSelf") as discovery_call,  # Detect an unnecessary discovery request.
        ):
            MSPLicenseExporter.licenses()  # WHY: exercise numbered and web-portal selection.
        fetch.assert_called_once_with(expected_msp_id)  # WHY: use the grant that the operator selected.
        discovery_call.assert_not_called()  # WHY: use cached grants without another Mist request.
        selection_prompt.assert_any_call(  # WHY: keep the named answer compatible with the portal.
            "Select MSP by number, or q to cancel: ", allow_empty=True, context="input_utils.msp_id"
        )
        expected_labels = ("North MSP", "role: admin", "MSP-msp-two", "role: read")  # WHY: expose names and roles.
        assert all(label in caplog.text for label in expected_labels)  # WHY: verify the available options.
        assert "Duplicate MSP" not in caplog.text and "Invalid MSP" not in caplog.text  # WHY: filter bad grants.
        captured = capsys.readouterr()  # WHY: inspect text emitted outside the logger.
        assert secret_marker not in caplog.text  # WHY: keep token values out of the application logs.
        assert secret_marker not in captured.out  # WHY: keep token values out of standard output.
        assert secret_marker not in captured.err  # WHY: keep token values out of standard error.

    def test_writes_nothing_when_the_msp_holds_no_license(self, fake_mh: Any) -> None:
        """An empty body must produce no summary row and no detail row."""
        with (  # Keep the empty-license case independent from Mist and terminal input.
            patch(  # Provide cached session state without using the active application.
                "src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver",
                fake_mh,
            ),
            patch.object(InputUtils, "safe_input", _answer_prompts({"msp_license.mode": "1"})),  # Default MSP path.
            patch.object(InputUtils, "prompt_msp_id", return_value="msp-1"),  # Select the fixture MSP.
            patch.object(  # Return an empty license response.
                MSPLicenseExporter._MSPLicenseSource, "_fetch", return_value={}
            ),
        ):
            MSPLicenseExporter.licenses()  # Run menu 238 through the empty-license path.
        fake_mh.DataExporter.write_with_format_selection.assert_not_called()  # Keep empty results out of storage.

    def test_swallows_an_sdk_error_so_the_menu_survives(self, fake_mh: Any, caplog: Any) -> None:
        """A network or SDK failure must be logged, not raised into the menu loop."""
        caplog.set_level("ERROR")  # WHY: the handler reports the failure at ERROR level.
        with (  # Keep the SDK error case independent from Mist and terminal input.
            patch(  # Provide cached session state without using the active application.
                "src.operations.exporting.export.msp_license_exporter.SourceDependencyResolver",
                fake_mh,
            ),
            patch.object(InputUtils, "safe_input", _answer_prompts({"msp_license.mode": "1"})),  # Default MSP path.
            patch.object(InputUtils, "prompt_msp_id", return_value="msp-1"),  # Select the fixture MSP.
            patch.object(  # WHY: inject an SDK failure before the exporter writes files.
                MSPLicenseExporter._MSPLicenseSource,  # Target the nested source that owns the SDK call.
                "_fetch",  # Replace the external request boundary.
                side_effect=RuntimeError("connection reset"),  # Simulate a recoverable connection failure.
            ),
        ):
            MSPLicenseExporter.licenses()  # WHY: the menu loop must keep running.
        assert "connection reset" in caplog.text  # WHY: the operator must receive the SDK failure.
        fake_mh.DataExporter.write_with_format_selection.assert_not_called()  # WHY: an SDK failure must not write data.


class TestPrimaryKeyStrategies:
    """Guard the two strategy entries the exporter routes through."""

    @pytest.mark.parametrize(
        ("api_function_name", "expected_key"),
        [("listMspLicenses", ["msp_id"]), ("listMspLicensesDetails", ["id"])],
    )
    def test_each_write_target_declares_a_natural_primary_key(self, api_function_name: str, expected_key: Any) -> None:
        """A natural key is what makes a repeat run upsert instead of duplicate."""
        entry = ENDPOINT_PRIMARY_KEY_STRATEGIES[api_function_name]  # WHY: the router reads this table.
        assert entry["type"] == "natural_pk"
        assert entry["primary_key"] == expected_key


class TestMenuRegistration:
    """Guard the menu wiring, which is what makes the exporter reachable."""

    def test_menu_238_calls_the_exporter_and_is_interactive_safe(self) -> None:
        """Menu 238 must route to the exporter and must skip the automated --test run."""
        import MistHelper  # WHY: menu_actions is the authoritative runtime mapping.
        from src.foundation.support.utils.operation_registry import OperationRegistry

        assert MistHelper.menu_actions["238"].handler is MSPLicenseExporter.licenses
        assert OperationRegistry.get("238")["category"] == "interactive_safe"
