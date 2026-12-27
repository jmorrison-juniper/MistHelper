### Keep empty streets and unassigned devices out of geocoding

- **Fixed**: Site matching marks an empty street and a known unassigned device as UNMATCHED. Neither row reaches fuzzy matching, and the audit builds no browser when every row is unmatched. Fuzzy matching still runs for a serial that is not in inventory. Issue #5697.
