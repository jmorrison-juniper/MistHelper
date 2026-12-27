### Keep empty streets and unassigned devices out of geocoding

- **Fixed**: Empty streets and unassigned devices remain `UNMATCHED`. If no row matches, the audit skips browser setup (#5697).
  The audit ignores refused or malformed SNMP settings and keeps the matched rows (#5719).
- **Security**: Matching and SNMP messages omit serials, site identifiers, and addresses. The saved comparison retains the address data (#5718).
