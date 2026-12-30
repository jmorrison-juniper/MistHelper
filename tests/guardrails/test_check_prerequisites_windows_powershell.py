"""Prove that check-prerequisites.ps1 lists feature documents on Windows PowerShell 5.1.

Issue #5638: Windows PowerShell 5.1 runs on the .NET Framework, which has no
``System.IO.Path.GetRelativePath`` method. The CI runners have no Windows PowerShell,
so the static member check protects the script on each platform. The behavior
checks run Windows PowerShell 5.1 where it exists and PowerShell 7 everywhere.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_DIRECTORY = Path(__file__).resolve().parents[2] / ".specify" / "scripts" / "powershell"
SHELLS = ("powershell", "pwsh")


class PowerShellCommands:
    """Hold the PowerShell programs that inspect check-prerequisites.ps1 without a feature run."""

    PARSE = (
        "$parseErrors = $null; "
        "$ast = [System.Management.Automation.Language.Parser]::ParseFile("
        "$env:PREREQUISITE_SCRIPT, [ref]$null, [ref]$parseErrors); "
        "if ($parseErrors) { throw ('Examined 1 script and found {0} parse errors.' -f $parseErrors.Count) }; "
    )
    HELPER = PARSE + (
        "$definition = $ast.Find({ param($node) "
        "$node -is [System.Management.Automation.Language.FunctionDefinitionAst] "
        "-and $node.Name -eq 'Get-FeatureRelativePath' }, $true); "
        ". ([scriptblock]::Create($definition.Extent.Text)); "
        "try { Get-FeatureRelativePath -FeatureDir $env:PREREQUISITE_FEATURE -Path $env:PREREQUISITE_DOCUMENT } "
        "catch { [Console]::Error.WriteLine($_.Exception.Message); exit 3 }"
    )
    STATIC_CALLS = PARSE + (
        "$calls = $ast.FindAll({ param($node) "
        "$node -is [System.Management.Automation.Language.InvokeMemberExpressionAst] -and $node.Static "
        "-and $node.Expression -is [System.Management.Automation.Language.TypeExpressionAst] }, $true); "
        "ConvertTo-Json -Compress -InputObject @($calls | ForEach-Object "
        "{ '{0}::{1}' -f $_.Expression.TypeName.FullName, $_.Member.Value })"
    )
    CORE_ONLY_PATH_MEMBERS = frozenset(
        {"getrelativepath", "trimendingdirectoryseparator", "endsindirectoryseparator", "join"}
    )

    @classmethod
    def core_only_calls(cls, calls: list[str]) -> list[str]:
        """Return each static call to a System.IO.Path member that Windows PowerShell 5.1 does not have."""
        found = []  # Collect each call that Windows PowerShell 5.1 cannot run.
        for call in calls:  # Examine each static call that the parser found.
            type_name, _, member = call.lower().partition("::")  # Split 'IO.Path::GetFullPath' into its two parts.
            if type_name.removeprefix("system.") == "io.path" and member in cls.CORE_ONLY_PATH_MEMBERS:
                found.append(call)  # Keep the spelling of the script for the failure message.
        return found  # An empty list means that each call exists in Windows PowerShell 5.1.


class PrerequisiteRepository:
    """Run check-prerequisites.ps1 inside an isolated repository-shaped directory."""

    def __init__(self, root: Path) -> None:
        """Copy the Spec Kit scripts, because common.ps1 finds the root from the .specify folder."""
        self.root = root  # Keep each run inside the pytest temporary directory.
        self.script = root / ".specify" / "scripts" / "powershell" / "check-prerequisites.ps1"  # Run the copy.
        shutil.copytree(SCRIPT_DIRECTORY, self.script.parent)  # Copy common.ps1 and its siblings beside the script.

    @staticmethod
    def executable(shell: str) -> str:
        """Return the path of the shell, or stop the test with the cause."""
        if shell == "powershell" and sys.platform != "win32":  # Windows PowerShell 5.1 ships with Windows only.
            pytest.skip("Windows PowerShell 5.1 exists on Windows only. The static member check covers this platform.")
        command = shutil.which(shell)  # Find the shell on the PATH of this test process.
        if command is None:  # A missing shell must not pass as a green result.
            pytest.fail(f"Install {shell} to verify check-prerequisites.ps1.")
        return command  # Give the caller an absolute executable path.

    def feature(self, design: bool) -> Path:
        """Create a feature that holds each optional document in the design layout or the root layout."""
        feature = self.root.joinpath("specs", "numbered", "0", "0", "1", "1", "4", "0", "2", "3", "4263-first")
        documents = feature / "design" if design else feature  # Select the folder that holds the optional documents.
        (documents / "contracts").mkdir(parents=True)  # Create the feature, the document folder, and contracts.
        for name in ("spec.md", "plan.md", "tasks.md"):  # The required documents always sit at the feature root.
            (feature / name).write_text("# Isolated feature\n", encoding="utf-8")  # Give each file content.
        for name in ("research.md", "data-model.md", "quickstart.md"):  # Add each optional document.
            (documents / name).write_text("# Isolated design\n", encoding="utf-8")  # Give each file content.
        (documents / "contracts" / "paths.md").write_text("# Contract\n", encoding="utf-8")  # A contracts child.
        return feature  # Give the caller the selected feature directory.

    def run(self, shell: str, arguments: list[str], selection: dict[str, str]) -> subprocess.CompletedProcess[str]:
        """Run one shell command with only the given Spec Kit variables in its environment."""
        environment = {key: value for key, value in os.environ.items() if not key.startswith("SPECIFY_")}
        environment.update(selection)  # Issue #5641: SPECIFY_INIT_DIR stops Windows PowerShell 5.1 in common.ps1.
        environment["PREREQUISITE_SCRIPT"] = str(self.script)  # Let the inspection programs parse the copy.
        return subprocess.run(  # Start a separate shell, as an operator does.
            [self.executable(shell), "-NoProfile", "-ExecutionPolicy", "Bypass", *arguments],
            cwd=self.root,  # Let common.ps1 find the isolated .specify folder.
            env=environment,  # Keep the feature selection in this child process only.
            capture_output=True,  # Read the JSON from stdout and each error from stderr.
            text=True,  # Decode the output for stable assertions.
            timeout=120,  # Bound a slow shell start on a busy Windows host.
            check=False,  # Let each test examine the exit code.
        )


class TestCheckPrerequisitesPathCompatibility:
    """Keep the document list identical on Windows PowerShell 5.1 and PowerShell 7."""

    @pytest.mark.parametrize("shell", SHELLS)
    @pytest.mark.parametrize("design", [True, False], ids=["design-layout", "root-layout"])
    def test_lists_relative_documents(self, tmp_path: Path, shell: str, design: bool) -> None:
        """Require the same relative AVAILABLE_DOCS entries that GetRelativePath returned in PowerShell 7."""
        repository = PrerequisiteRepository(tmp_path)  # Isolate the scripts from the real feature pointer.
        feature = repository.feature(design)  # Create every optional document.
        arguments = ["-File", str(repository.script), "-Json", "-RequireTasks", "-IncludeTasks"]  # The issue command.
        result = repository.run(shell, arguments, {"SPECIFY_FEATURE_DIRECTORY": str(feature)})  # Select the feature.
        assert result.returncode == 0, result.stderr  # Issue #5638 failed here with MethodNotFound.
        payload = json.loads(result.stdout)  # The JSON mode prints one object.
        folder = ("design",) if design else ()  # The relative entries start below the feature directory.
        names = ("research.md", "data-model.md", "contracts", "quickstart.md")  # The fixed contract order.
        assert payload["AVAILABLE_DOCS"] == [str(Path(*folder, name)) for name in names] + ["tasks.md"]
        assert os.path.samefile(payload["FEATURE_DIR"], feature)  # The script reports the selected feature.

    @pytest.mark.parametrize("shell", SHELLS)
    def test_helper_accepts_trailing_separator(self, tmp_path: Path, shell: str) -> None:
        """Remove the feature prefix when the selected feature directory ends with a separator."""
        repository = PrerequisiteRepository(tmp_path)  # Provide the script that holds the helper.
        feature = tmp_path / "specs" / "4263-first"  # The helper computes text only, so no folder is necessary.
        selection = {
            "PREREQUISITE_FEATURE": str(feature) + os.sep,  # A trailing separator, as an operator can type it.
            "PREREQUISITE_DOCUMENT": str(feature / "design" / "research.md"),  # A document below the feature.
        }
        result = repository.run(shell, ["-Command", PowerShellCommands.HELPER], selection)  # Call the helper.
        assert result.returncode == 0, result.stderr  # The document is inside the feature directory.
        assert result.stdout.strip() == str(Path("design", "research.md"))  # The platform separator stays.

    @pytest.mark.parametrize("shell", SHELLS)
    @pytest.mark.parametrize("outside", ["sibling-prefix", "parent-escape"])
    def test_helper_refuses_path_outside_feature(self, tmp_path: Path, shell: str, outside: str) -> None:
        """Refuse a sibling that shares the name prefix and a path that escapes through parent segments."""
        repository = PrerequisiteRepository(tmp_path)  # Provide the script that holds the helper.
        feature = tmp_path / "specs" / "4263-first"  # The helper computes text only, so no folder is necessary.
        documents = {
            "sibling-prefix": str(feature.parent / "4263-first-copy" / "research.md"),  # Same text prefix.
            "parent-escape": os.path.join(str(feature), "design", "..", "..", "outside", "research.md"),  # Escapes.
        }
        selection = {"PREREQUISITE_FEATURE": str(feature), "PREREQUISITE_DOCUMENT": documents[outside]}
        result = repository.run(shell, ["-Command", PowerShellCommands.HELPER], selection)  # Call the helper.
        assert result.returncode == 3, result.stderr  # The helper threw, so the catch block set exit code 3.
        assert "Feature document is outside the feature directory" in result.stderr  # The refusal names the cause.
        assert result.stdout.strip() == ""  # No relative path reaches the JSON list.

    def test_script_avoids_core_only_path_members(self, tmp_path: Path) -> None:
        """Reject each System.IO.Path method that Windows PowerShell 5.1 does not have."""
        repository = PrerequisiteRepository(tmp_path)  # Parse the same copy that the behavior tests run.
        result = repository.run("pwsh", ["-Command", PowerShellCommands.STATIC_CALLS], {})  # List static calls.
        assert result.returncode == 0, result.stderr  # A missing or unreadable script fails the guard.
        calls = json.loads(result.stdout)  # Each entry is 'Type::Member' as the script writes it.
        print(f"Examined {len(calls)} static method calls in check-prerequisites.ps1.")  # Report the guard scope.
        assert len(calls) >= 1, "The guard found no static method call, so it examined nothing."  # Prove the input.
        found = PowerShellCommands.core_only_calls(calls)  # Keep only the calls that 5.1 cannot run.
        assert found == [], f"Windows PowerShell 5.1 has no {found}. Issue #5638."  # Name each incompatible call.
