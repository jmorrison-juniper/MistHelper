### Menu 195 protects correction details

- **Fixed**: A declined correction no longer logs the site identifier. The correction report omits raw exception messages (#5722).
- **Removed**: The unused `AddressAuditEngine.apply_corrections` method only raised an error. Use the separate terminal review (#5722).
