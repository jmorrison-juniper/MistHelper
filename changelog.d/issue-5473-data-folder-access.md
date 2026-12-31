### Data folder access for the service account and a custom SSH account

- **Fixed**: The container startup no longer gives the data folder to a custom SSH account. The services keep their write access through the shared group `misthelper-shared`, so the metrics gateway starts and writes its log file. With the default account, the startup gives the data folder owner to the service account, so a folder that an earlier run left under another owner accepts the service writes. Issue #5473.
