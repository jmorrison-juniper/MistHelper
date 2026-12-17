# Validation Guide: Licensing comparison parity

## Preconditions

Use the feature worktree and its Python 3.15 environment.
Use synthetic responses only.
Do not enter production credentials in a test.

## Source calculation fixture

Enter purchases `SUB-AI=10`, `SUB-MAN=2`, and `SUB-EX24=3`.
Use aggregate entitlement `SUB-MAN=7` and `SUB-VNA=12`.
Verify remaining values `SUB-MAN=5`, `SUB-VNA=-2`, and `SUB-EX24=3`.
Verify `SUB-AST`, `SUB-ENG`, and `SUB-PMA` each have ten remaining licenses.

## Manual and CSV journey

Select two synthetic organizations.
Add one manual organization with distinct usage and entitlement.
Calculate the comparison-wide purchase pool.
Download the CSV.
Compare every displayed value with the matching CSV cell.
Verify that formula-like names remain text.

## Discovery safety

Return two valid MSP pages and verify their combined result.
Return a failed second page and verify an explicit refusal.
Repeat with malformed rows and a repeated continuation.
Verify that no organization-specific request follows an incomplete access result.

## Local commands

```powershell
python -m pytest -q tests\integration\web_portal\licensing_comparison --tb=short
python -m pytest -q tests\e2e\web_portal\licensing_comparison --browser chromium --tb=short
python -m pytest -q tests\unit\mist_access_auth_operator tests\unit\licensing_history --tb=short
python -m ruff check .
python -m black --check .
```

Run the configured type, complexity, security, documentation, symbol, and test-quality gates before push.
Run the source offline Node fixture from its preserved scratch directory.
Retain failed browser screenshots under `test-artifacts/`.

## Deployment proof

Wait for the protected pull request checks and CodeQL.
Verify the exact merge revision on the replacement application image.
Replace only the application service.
Preserve the data services and data bind.
Verify readiness and inspect the updated portal without entering account credentials.
