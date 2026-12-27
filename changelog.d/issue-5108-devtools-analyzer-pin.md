### Test quality analyzer update

- **Changed**: The development tools pin moves to `misthelper-devtools` v0.6.6 at commit `69e7528b`. The test quality analyzer now reads source constructors, callable annotations, and modules under `src/`. The settings file uses the current rule names. The baseline adds 174 edge-case findings that the analyzer could not see before and removes 349 entries for findings that no longer occur. Issues #5108 and #5282.
