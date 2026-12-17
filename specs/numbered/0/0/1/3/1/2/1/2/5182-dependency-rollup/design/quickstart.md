# Dependency Roll-up Validation

Use the project Python 3.15.2 environment. Run these commands from the repository root.

## Update the Lock and Exports

1. Change the Pylint pin in `pyproject.toml`.
2. Update the lock for Pylint and its resolved dependencies:

   ```powershell
   uv lock --upgrade-package pylint
   ```

3. Generate both pip exports from the lock:

   ```powershell
   uv export --locked --no-hashes --no-emit-project --output-file requirements.txt
   uv export --locked --no-hashes --no-emit-project --extra dev --output-file requirements-dev.txt
   ```

4. Update the workflow pin and the matching guard value in the same change.

## Validate

```powershell
uv lock --check
python -m pytest -q tests/guardrails/test_dependency_lock_file.py tests/guardrails/test_dependency_export.py tests/guardrails/test_dependency_declaration_parity.py tests/guardrails/test_dependency_lock_workflow.py tests/guardrails/test_auto_merge_issue_close.py
python -m pylint src/ --fail-under=9.5
```

The lock check must pass. The focused tests must pass. Pylint must meet the project score threshold.
