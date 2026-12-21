### Show an unavailable gateway table after a failed overview

- **Changed**: When the WAN collector is disabled, the dashboard explains that a browser reload does not collect data. The dashboard requires a complete cached snapshot. Issue #5316.
- **Fixed**: The WAN dashboard replaces the `Loading gateways.` text with an unavailable message when the overview request fails. Filter changes keep that message. Issue #5316.
- **Removed**: The WAN dashboard no longer shows a fictional gateway preview. Counts show `--` until the dashboard reads a complete snapshot. Issue #5316.
