# Quickstart: Verify the MSP Picker

## Prerequisites

Create and activate the worktree environment before you run the tests.

```powershell
uv run --no-project --python 3.15.2 python scripts/bootstrap_worktree.py
.venv\Scripts\Activate.ps1
```

If the configured package index does not match `uv.lock`, rerun the bootstrap with `--public-lock-index`. The option changes the index for that run only.

## Focused Tests

Run the exporter tests and the portal answer-contract tests.

```powershell
python -m pytest tests\unit\export\test_msp_license_exporter.py tests\unit\web_portal\test_portal_required_answers.py
```

## Expected Results

- Multiple unique grants produce one numbered item for each MSP.
- The selected number uses the matching MSP ID.
- The web portal MSP ID remains accepted.
- A single grant is selected without an ID prompt.
- No grants use the manual ID prompt.
- Cancellation and invalid input produce no request and no export write.
