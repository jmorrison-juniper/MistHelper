### Data folder access for a custom SSH account

- **Fixed**: The container startup no longer gives the data folder to a custom SSH account. The services keep their write access through the shared group `misthelper-shared`, so the metrics gateway starts and writes its log file. Issue #5473.
