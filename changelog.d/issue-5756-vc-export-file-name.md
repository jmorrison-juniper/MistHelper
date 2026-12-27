### Sanitize virtual chassis export file names

- **Fixed**: The virtual chassis export replaces characters that Windows does not allow, such as `<` and `>`, in the switch name before it writes the CSV file. Issue #5756.
