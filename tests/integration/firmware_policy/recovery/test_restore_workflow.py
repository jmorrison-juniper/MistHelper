"""Prove complete recovery coverage, ordered restoration, and precise partial results."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.operations.execution.firmware_policy.cli import PolicyMenuInputs, PolicyPrompt
from src.operations.execution.firmware_policy.recovery.backup import BackupAccess, BackupPin, PolicyBackup
from src.operations.execution.firmware_policy.recovery.cli import RestoreMenu
from src.operations.execution.firmware_policy.sdk import PolicyError
from tests.unit.prod_readiness.operations.execution.firmware.policy.fakes import ORG_ID, SITE_ID
from tests.unit.prod_readiness.operations.execution.firmware.policy.recovery.fakes import RestoreSession


def test_complete_restore_preserves_original_and_verifies_all_recovery_records(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Every current target must have a verified complete recovery record before writes."""
    session = RestoreSession(tmp_path)
    original = session.path.read_bytes()
    plan = session.prepare()
    preview = plan.preview()
    assert [target["changed_fields"] for target in preview["targets"]] == [1, 1]
    assert preview["excluded"] == {
        f"org:{ORG_ID}": [
            "outside_firmware_policy_scope",
            "normalized:auto_upgrade.day_of_week=any",
            "normalized:auto_upgrade.time_of_day=02:00",
        ],
        f"site:{SITE_ID}": ["outside_firmware_policy_scope"],
    }
    assert preview["restoration_scope"] == "firmware_policies_only"
    assert preview["normalizations"][f"org:{ORG_ID}"] == preview["excluded"][f"org:{ORG_ID}"][1:]
    verified: list[list[dict[str, Any]]] = []
    matched: list[BackupPin] = []  # Each pin whose raw bytes matched the recovery file
    verify = PolicyBackup.verify
    reread = PolicyBackup.reread  # Keep the production raw comparison for the wrapper to call
    put = session.mist_put

    def checked_verify(self: PolicyBackup, path: Path, records: list[dict[str, Any]]) -> BackupPin:
        """Record actual durable comparisons without weakening their behavior."""
        pin = verify(self, path, records)
        verified.append(records)
        return pin

    def checked_reread(self: PolicyBackup, pin: BackupPin) -> tuple[int, ...]:
        """Record each raw comparison only after the production check accepts it."""
        identity = reread(self, pin)  # A changed byte raises here and records nothing
        matched.append(pin)
        return identity

    def checked_put(uri: str, body: dict[str, Any]) -> Any:
        """Fail if any write precedes complete verified recovery coverage."""
        assert len(verified) == 1  # One complete parse compares every record of the recovery file
        assert len(matched) == 2 and matched[0] is matched[1]  # Preparation and apply match its raw bytes again
        assert {record["id"] for record in verified[-1]} == {ORG_ID, SITE_ID}
        assert all(
            record["settings"] == target.original for record, target in zip(verified[-1], plan.targets, strict=True)
        )
        return put(uri, body)

    monkeypatch.setattr(PolicyBackup, "verify", checked_verify)
    monkeypatch.setattr(PolicyBackup, "reread", checked_reread)
    monkeypatch.setattr(session, "mist_put", checked_put)
    result = session.workflow().apply(plan, "RESTORE")
    assert result.completed == [f"org:{ORG_ID}", f"site:{SITE_ID}"]
    assert result.failed == result.remaining == []
    assert result.backups_verified == 2
    assert session.writes == [
        (
            f"/api/v1/orgs/{ORG_ID}/setting",
            {"auto_upgrade": {"enabled": False, "day_of_week": "any", "time_of_day": "02:00"}},
        ),
        (f"/api/v1/sites/{SITE_ID}/setting", {"-auto_upgrade": ""}),
    ]
    assert session.path.read_bytes() == original
    assert session.settings[f"/api/v1/orgs/{ORG_ID}/setting"]["allow_mist"] is False
    assert session.settings[f"/api/v1/sites/{SITE_ID}/setting"]["dns_servers"] == ["1.1.1.1"]


@pytest.mark.parametrize("confirmation", ["", "restore", "RESTORE ", " RESTORE", "YES"])
def test_exact_confirmation_precedes_backups_and_writes(tmp_path: Path, confirmation: str) -> None:
    """Do not accept trimmed or lower-case substitutes for the required word."""
    session = RestoreSession(tmp_path)
    plan = session.prepare()
    with pytest.raises(PolicyError, match="RESTORE exactly"):
        session.workflow().apply(plan, confirmation)
    assert session.writes == []
    assert len(list(session.backup.root.iterdir())) == 1


@pytest.mark.parametrize("change", ["settings", "source", "cloud", "membership", "cancel"])
def test_stale_or_cancelled_plan_stops_before_recovery_and_writes(
    tmp_path: Path, monkeypatch: Any, change: str
) -> None:
    """Every preview dependency must remain current before the recovery gate."""
    session = RestoreSession(tmp_path)
    plan = session.prepare()
    workflow = session.workflow()
    if change == "settings":
        session.settings[f"/api/v1/orgs/{ORG_ID}/setting"]["allow_mist"] = True
    elif change == "source":
        document = json.loads(session.path.read_text())
        document["records"][0]["settings"]["allow_mist"] = False
        document["sha256"] = PolicyBackup.digest(document["records"])
        session.path.write_text(json.dumps(document))
    elif change == "cloud":
        session.cloud = "api.eu.mist.com"
    elif change == "membership":
        monkeypatch.setattr(workflow.api, "sites", lambda organization: [])
    else:
        workflow.stopped = lambda: True
    with pytest.raises(PolicyError):
        workflow.apply(plan, "RESTORE")
    assert session.writes == []
    assert len(list(session.backup.root.iterdir())) == 1


@pytest.mark.parametrize("stage", ["save", "verify", "reread"])
def test_failed_recovery_gate_sends_no_write(tmp_path: Path, monkeypatch: Any, stage: str) -> None:
    """A failed durable recovery step cannot become a partially protected restore."""
    session = RestoreSession(tmp_path)
    plan = session.prepare()

    def failed(*args: Any) -> Any:
        """Simulate an unavailable recovery store without bypassing the workflow."""
        raise PolicyError("The recovery backup failed.")

    monkeypatch.setattr(PolicyBackup, stage, failed)
    with pytest.raises(PolicyError, match="recovery backup failed"):
        session.workflow().apply(plan, "RESTORE")
    assert session.writes == []


def test_private_recovery_access_precedes_backup_contents_and_cloud_writes(tmp_path: Path, monkeypatch: Any) -> None:
    """An unproven recovery-file ACL must stop before settings enter that file."""
    session = RestoreSession(tmp_path)
    plan = session.prepare()
    verify = BackupAccess.verify

    def access(path: Path, directory: bool = False, **evidence: Any) -> None:
        """Reject only a new recovery file while retaining the original source checks."""
        if not directory and path != session.path:
            raise PolicyError("Recovery file access could not be verified.")
        verify(path, directory=directory, **evidence)

    monkeypatch.setattr(BackupAccess, "verify", access)
    with pytest.raises(PolicyError, match="Recovery file access"):
        session.workflow().apply(plan, "RESTORE")
    assert session.writes == []
    recovery = [path for path in session.backup.root.iterdir() if path != session.path]
    assert len(recovery) == 1
    assert recovery[0].read_bytes() == b""


def test_recovery_bundle_must_pass_the_same_restore_loader_before_writes(tmp_path: Path) -> None:
    """A durable recovery file outside supported restore bounds cannot permit a change."""
    session = RestoreSession(tmp_path)
    session.settings[f"/api/v1/orgs/{ORG_ID}/setting"]["ssr"]["conductor_token"] = "x" * (8 * 1024 * 1024)
    original = session.path.read_bytes()
    with pytest.raises(PolicyError, match="could not be verified"):
        session.workflow().apply(session.prepare(), "RESTORE")
    assert session.writes == []
    assert session.path.read_bytes() == original


@pytest.mark.parametrize("status", [400, 403, 500, 503])
@pytest.mark.parametrize("scope", ["org", "site"])
def test_failed_write_stops_with_precise_partial_result(tmp_path: Path, status: int, scope: str) -> None:
    """An attempted failed target differs from verified and unattempted targets."""
    session = RestoreSession(tmp_path)
    session.status = status
    session.fail_write = (
        f"/api/v1/{'orgs' if scope == 'org' else 'sites'}/{ORG_ID if scope == 'org' else SITE_ID}/setting"
    )
    result = session.workflow().apply(session.prepare(), "RESTORE")
    assert result.failed == [f"{scope}:{ORG_ID if scope == 'org' else SITE_ID}"]
    assert result.completed == ([f"org:{ORG_ID}"] if scope == "site" else [])
    assert result.remaining == ([f"site:{SITE_ID}"] if scope == "org" else [])
    assert len(session.writes) == (2 if scope == "site" else 1)
    assert f"HTTP {status}" in result.error
    assert "private-fixture" not in str(result)


def test_failed_saved_state_stops_later_scopes(tmp_path: Path) -> None:
    """A successful status without persistence must not count as completed."""
    session = RestoreSession(tmp_path)
    session.ignore_write = True
    result = session.workflow().apply(session.prepare(), "RESTORE")
    assert result.completed == []
    assert result.failed == [f"org:{ORG_ID}"]
    assert result.remaining == [f"site:{SITE_ID}"]
    assert len(session.writes) == 1


def test_restore_only_policies_preserves_120kb_current_siblings_and_unknown_fields(tmp_path: Path) -> None:
    """Historic unknown fields never enter requests, while current parent siblings retain exact values."""
    session = RestoreSession(tmp_path)
    org_uri = f"/api/v1/orgs/{ORG_ID}/setting"
    site_uri = f"/api/v1/sites/{SITE_ID}/setting"
    session.saved[0]["settings"]["ssr"] = {
        "conductor_token": "historic",
        "auto_upgrade": {"enabled": False, "version": "old-version"},
    }
    session.saved[0]["settings"]["historic_unknown"] = "historic"
    session.saved[1]["settings"]["switch"] = {
        "unknown_readonly": ORG_ID,
        "auto_upgrade": {"enabled": True, "snapshot": False},
    }
    session.path = session.backup.save(session.saved).path
    session.settings[org_uri]["ssr"] = {
        "conductor_token": "x" * 121856,
        "unknown": None,
        "auto_upgrade": {"enabled": True, "version": "current-version"},
    }
    session.settings[org_uri]["uwb_config"] = {"port": None}
    session.settings[site_uri]["switch"] = {"current_unknown": None}
    result = session.workflow().apply(session.prepare(), "RESTORE")
    assert result.failed == []
    org_body, site_body = [body for uri, body in session.writes]
    assert set(org_body) == {"auto_upgrade", "ssr"}
    assert org_body["ssr"] == {
        "conductor_token": "x" * 121856,
        "unknown": None,
        "auto_upgrade": {"enabled": False, "version": "old-version"},
    }
    assert site_body["switch"] == {
        "current_unknown": None,
        "auto_upgrade": {"enabled": True, "snapshot": False},
    }
    assert "historic_unknown" not in session.settings[org_uri]
    assert session.settings[org_uri]["uwb_config"] == {"port": None}
    assert "unknown_readonly" not in session.settings[site_uri]["switch"]
    assert session.settings[site_uri]["dns_servers"] == ["1.1.1.1"]


def test_restore_readback_rejects_unrelated_current_setting_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A persisted policy cannot hide an unexpected unrelated setting change."""
    session = RestoreSession(tmp_path)
    put = session.mist_put

    def changed(uri: str, body: dict[str, Any]) -> Any:
        """Return successful policy persistence with an unrelated server mutation."""
        response = put(uri, body)
        session.settings[uri]["allow_mist"] = True
        return response

    monkeypatch.setattr(session, "mist_put", changed)
    result = session.workflow().apply(session.prepare(), "RESTORE")
    assert result.completed == []
    assert result.failed == [f"org:{ORG_ID}"]
    assert len(session.writes) == 1


@pytest.mark.parametrize(
    "selection", [[f"site:{SITE_ID}"], [f"org:{ORG_ID}", f"site:{SITE_ID}", f"site:{SITE_ID}"], ["site:unknown"]]
)
def test_invalid_selection_dependencies_fail(tmp_path: Path, selection: list[str]) -> None:
    """A site cannot restore without its organization or through an invented record."""
    session = RestoreSession(tmp_path)
    with pytest.raises(PolicyError):
        session.workflow().prepare(session.path.stem, selection, session.cloud)
    assert session.writes == []


@pytest.mark.parametrize("dry_run", [False, True])
def test_cli_complete_and_dry_run(tmp_path: Path, monkeypatch: Any, capsys: Any, dry_run: bool) -> None:
    """The real menu shares complete restoration guards and keeps values private."""
    session = RestoreSession(tmp_path)
    choices = iter(["1", "A", session.cloud])
    prompt = PolicyPrompt(reader=lambda prompt: next(choices))
    monkeypatch.setattr(
        "src.operations.execution.firmware_policy.recovery.cli.InputUtils.safe_input", lambda *args, **kwargs: "RESTORE"
    )
    menu = RestoreMenu(
        session.workflow().api, PolicyMenuInputs(lambda: ORG_ID, dry_run=dry_run, data_directory=tmp_path), prompt
    )
    menu.run()
    assert len(session.writes) == (0 if dry_run else 2)
    assert "private-fixture" not in capsys.readouterr().out
    assert len(list(session.backup.root.iterdir())) == (1 if dry_run else 2)


@pytest.mark.parametrize("content", [b"", b"bad json"])
def test_complete_workflow_rejects_unreadable_source_before_sdk(tmp_path: Path, content: bytes) -> None:
    """No known selection can bypass the complete source parsing gate."""
    session = RestoreSession(tmp_path)
    session.path.write_bytes(content)
    with pytest.raises(PolicyError, match="could not be read or parsed"):
        session.prepare()
    assert session.writes == []
    assert session.reads == []
