### Operator worker timeout validation

- **Fixed**: The operator worker client now refuses a zero, negative, non-finite, or non-numeric timeout. A constructor refuses the value with a `ValueError`, and a request returns the fixed reason `invalid_timeout` without starting a worker. Issue #5283.
