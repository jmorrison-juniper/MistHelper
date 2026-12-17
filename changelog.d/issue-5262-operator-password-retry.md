### Operator password session retry

- **Fixed**: Password sessions in the operator worker now report HTTP 429 after bounded SDK retries, instead of an IndexError during token rotation. Issues #5262 and #5263.
