# Quickstart: Preserve Exact Dependency Pins

## Prerequisites

- Create the project virtual environment with the repository bootstrap instructions.
- Use Python 3.15.2 and the locked development dependencies.

## Validate

Run the focused dependency-check tests:

```powershell
python -m pytest tests\unit\config\foundation\runtime\startup\bootstrap\dependency\test_dependency_check_paths.py
```

Check the changed Python files:

```powershell
python -m py_compile src\foundation\runtime\bootstrap\dependency_check.py
python -m ruff check src\foundation\runtime\bootstrap\dependency_check.py tests\unit\config\foundation\runtime\startup\bootstrap\dependency\test_dependency_check_paths.py
python -m black --check src\foundation\runtime\bootstrap\dependency_check.py tests\unit\config\foundation\runtime\startup\bootstrap\dependency\test_dependency_check_paths.py
```

## Expected Results

- Tests confirm a matching exact pin is not upgraded when a newer release exists.
- Tests confirm an exact pin that the installed version does not meet still uses the repair path.
- Tests confirm a flexible requirement keeps its current upgrade behavior.
- Compile, lint, and format commands exit successfully.
