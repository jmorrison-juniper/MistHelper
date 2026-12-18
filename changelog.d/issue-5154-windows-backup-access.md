### Repair Windows firmware backup access checks

- **Fixed**: On Windows, the private firmware backup access check reads the ACL in process from the bound handle. It no longer starts PowerShell for each backup write. The check still requires the current owner and a non-null DACL, and it rejects any other account with access. Issues #5154, #5013, and #5204.
- **Fixed**: The backup file identity now reads change time from an open handle on every check. A Windows path report of change time can lag behind an edit, so a same-size edit with a restored modification time failed to appear. Issue #5176.
