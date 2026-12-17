### Repair Windows firmware backup access checks

- **Fixed**: On Windows, the private firmware backup access check now reads the ACL through .NET, not `Get-Acl`. Windows PowerShell 5.1 cannot autoload `Get-Acl` when Python starts it, so each backup failed with a generic ownership error. The check still requires the current owner and a non-null DACL, and it rejects any other account with access. Issues #5154 and #5013.
- **Fixed**: The backup file identity now reads change time from an open handle on every check. A Windows path report of change time can lag behind an edit, so a same-size edit with a restored modification time failed to appear. Issue #5176.
