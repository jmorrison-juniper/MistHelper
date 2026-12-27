"""Guardrails for the reviewed pip-audit exception for Pillow.

Issue #5408 recorded that `pip-audit -r requirements.txt` reports
CVE-2026-137940, also tracked as GHSA-rr9w-vmjp-9cg9, in Pillow 13.0.0. The
fault is in `ImageMath` integer division and modulo on a crafted signed 32-bit
image. On 2026-12-27 the advisory listed no patched release, and the upstream
fix in python-pillow/Pillow#10641 was not on PyPI.

No MistHelper file and no installed package that requires Pillow names
`ImageMath`, so the product cannot reach the fault. The quality gate workflow
ignores this one advisory under the documented `--ignore-vuln` procedure.

These tests keep the exception narrow. A test fails when the workflow ignores
an advisory that this file does not list, when the Pillow pin changes, or when
a scanned file names `ImageMath`.
"""

import importlib.metadata
import re
import shlex
from collections.abc import Iterable
from pathlib import Path

import yaml
from packaging.requirements import InvalidRequirement, Requirement

# The workflow and the pins sit three directories above this test file.
REPO_ROOT = Path(__file__).resolve().parent.parent.parent

# Name the workflow once, because two tests read the audit step.
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"

# Name the runtime pin file once, because the audit reads this file.
REQUIREMENTS = REPO_ROOT / "requirements.txt"

# Map each reviewed advisory to the package and the exact pin that the review covered.
REVIEWED = {"CVE-2026-137940": ("pillow", "13.0.0")}

# Name the vulnerable Pillow module once, because a reference outside Pillow voids the review.
VULNERABLE_NAME = "ImageMath"

# List the MistHelper paths that ship in the product image.
PRODUCT_PATHS = ("MistHelper.py", "wsgi.py", "wsgi_capture.py", "src", "web_portal", "scripts")

# Skip the two distributions that the other scans cover or that hold the fault itself.
SKIPPED_DISTRIBUTIONS = frozenset({"pillow", "misthelper"})


def audit_arguments() -> list[str]:
    """Return the argument list of the one pip-audit step in the quality gate workflow."""
    workflow = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))  # Parse with an explicit encoding.
    steps = workflow["jobs"]["pip_audit"]["steps"]  # Read the steps of the required audit job.
    commands = [step["run"] for step in steps if step.get("name") == "Run pip-audit"]  # Find the audit step.
    assert len(commands) == 1, f"Expected one 'Run pip-audit' step, found {len(commands)}."  # Refuse a drift.
    return shlex.split(commands[0])  # Split the command as a shell would.


def ignored(arguments: list[str]) -> set[str]:
    """Return each advisory that an `--ignore-vuln` flag names in `arguments`."""
    found = set()  # Collect each advisory once.
    for index, value in enumerate(arguments):  # Read each argument with its position.
        if value == "--ignore-vuln" and index + 1 < len(arguments):  # The separate form names the next value.
            found.add(arguments[index + 1])  # Keep the advisory that follows the flag.
        elif value.startswith("--ignore-vuln="):  # The joined form holds the value after the sign.
            found.add(value.split("=", 1)[1])  # Keep the advisory after the sign.
    return found  # Give the caller every ignored advisory.


def pinned(name: str, text: str) -> str | None:
    """Return the exact pinned version of `name` in requirements `text`, or None."""
    pattern = re.compile(rf"^{re.escape(name)}==([^\s;#\\]+)", re.IGNORECASE | re.MULTILINE)  # Match one pin line.
    match = pattern.search(text)  # Find the first pin of the package.
    return match.group(1) if match else None  # Report an absent pin as None.


def references(files: Iterable[Path]) -> tuple[int, list[Path]]:
    """Count the scanned files and return each file that names the vulnerable module."""
    scanned = 0  # Count each file, so an empty scan is visible.
    found: list[Path] = []  # Collect each file that names the module.
    for path in files:  # Read each file once.
        scanned += 1  # Count the file before the read, so an unreadable file still counts.
        if VULNERABLE_NAME in path.read_text(encoding="utf-8", errors="replace"):  # Search the full text.
            found.append(path)  # Keep the file for the failure message.
    return scanned, found  # Give the caller the count and the matches.


def product_files() -> list[Path]:
    """Return each Python file in the MistHelper paths that ship in the product image."""
    files: list[Path] = []  # Collect the files in a stable order.
    for name in PRODUCT_PATHS:  # Read each product path.
        path = REPO_ROOT / name  # Build the path with the path library.
        if path.is_file():  # A root module is one file.
            files.append(path)  # Keep the module.
        elif path.is_dir():  # A package holds many files.
            files.extend(sorted(path.rglob("*.py")))  # Keep each Python file in the package.
    return files  # Give the caller every product file.


def requires_pillow(requirements: Iterable[str]) -> bool:
    """Return True when one requirement string in `requirements` names Pillow."""
    for text in requirements:  # Read each declared requirement.
        try:  # Guard the parse, because a malformed entry raises.
            if Requirement(text).name.lower() == "pillow":  # Compare the normalized project name.
                return True  # One match is enough.
        except InvalidRequirement:  # A malformed entry cannot name Pillow.
            continue  # Read the next entry.
    return False  # No entry names Pillow.


def dependent_files() -> list[Path]:
    """Return the installed Python files of each distribution that requires Pillow."""
    files: list[Path] = []  # Collect the files of every dependent distribution.
    for distribution in importlib.metadata.distributions():  # Read each installed distribution.
        name = (distribution.metadata["Name"] or "").lower()  # Normalize the project name.
        if name in SKIPPED_DISTRIBUTIONS or not requires_pillow(distribution.requires or ()):  # Keep dependents.
            continue  # Read the next distribution.
        for entry in distribution.files or ():  # Read each recorded file of the dependent.
            path = Path(str(distribution.locate_file(entry)))  # Resolve the recorded path.
            if path.suffix == ".py" and path.is_file():  # Keep only Python source that exists.
                files.append(path)  # Keep the file for the scan.
    return files  # Give the caller every dependent file.


def test_only_reviewed_advisories_are_ignored() -> None:
    """Fail when the workflow ignores an advisory that this file does not list."""
    found = ignored(audit_arguments())  # Read the live workflow flags.
    print(f"Checked {len(found)} ignored advisories in {CI_WORKFLOW.name}: {sorted(found)}")  # Report the count.
    unreviewed = sorted(found - set(REVIEWED))  # Find each advisory with no review record.
    assert unreviewed == [], f"Record a review in REVIEWED before you ignore {unreviewed}."  # Name the gap.


def test_ignored_advisories_match_reviewed_pins() -> None:
    """Fail when the pin of a package with an active exception changes."""
    text = REQUIREMENTS.read_text(encoding="utf-8")  # Read the runtime pins once.
    active = sorted(ignored(audit_arguments()) & set(REVIEWED))  # Check only the exceptions in use.
    print(f"Checked {len(active)} active audit exceptions against {REQUIREMENTS.name}")  # Report the count.
    stale = [item for item in active if pinned(REVIEWED[item][0], text) != REVIEWED[item][1]]  # Find a moved pin.
    assert stale == [], (  # Name each exception that the new pin voids.
        f"The pin changed for {stale}. Remove the --ignore-vuln entry from ci.yml and from REVIEWED, "
        f"then run 'pip-audit -r requirements.txt' again."
    )


def test_product_never_names_imagemath() -> None:
    """Fail when a MistHelper product file names the vulnerable Pillow module."""
    scanned, found = references(product_files())  # Scan every product file.
    print(f"Scanned {scanned} MistHelper files for {VULNERABLE_NAME}")  # Report the count.
    assert scanned > 100, f"The scan read {scanned} files, so it cannot prove the exception."  # Refuse a blind scan.
    assert found == [], f"Review issue #5408 again, because these files name {VULNERABLE_NAME}: {found}"


def test_pillow_dependents_never_name_imagemath() -> None:
    """Fail when an installed package that requires Pillow names the vulnerable module."""
    scanned, found = references(dependent_files())  # Scan every dependent package.
    print(f"Scanned {scanned} files from installed packages that require Pillow")  # Report the count.
    assert scanned > 0, "No installed package that requires Pillow was found, so the scan proves nothing."
    assert found == [], f"Review issue #5408 again, because these files name {VULNERABLE_NAME}: {found}"


def test_scan_reports_a_reference(tmp_path: Path) -> None:
    """Prove that the scan can fail on a file that names the vulnerable module."""
    clean = tmp_path / "clean.py"  # Build a file that uses the safe image module.
    clean.write_text("from PIL import Image\n", encoding="utf-8")  # Write the safe import.
    risky = tmp_path / "risky.py"  # Build a file that uses the vulnerable module.
    risky.write_text("from PIL import ImageMath\n", encoding="utf-8")  # Write the vulnerable import.
    assert references([clean, risky]) == (2, [risky])  # Expect both files counted and one match.


def test_audit_flag_forms() -> None:
    """Prove that the parser reads both flag forms and that a pin change is visible."""
    arguments = shlex.split("pip-audit -r requirements.txt --ignore-vuln A --ignore-vuln=B")  # Use both forms.
    assert ignored(arguments) == {"A", "B"}  # Expect both advisories.
    assert pinned("pillow", "pillow==13.0.1 \\\n") == "13.0.1"  # Expect the moved pin, not the reviewed pin.
    assert requires_pillow(["Pillow>=9; extra == 'image'", "numpy"]) is True  # Expect a marked entry to count.
    assert requires_pillow(["pillow-heif>=1"]) is False  # Expect a similar name not to count.
