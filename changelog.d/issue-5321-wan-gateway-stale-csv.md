### WAN gateway CSV export for a verified stale snapshot

- **Fixed**: The WAN dashboard gateway export returns a CSV file for a verified stale snapshot. The file name and the `X-WAN-Data-Status` and `X-WAN-Snapshot-Collected-At` headers name the stale state and the UTC snapshot time. Partial, unavailable, error, and unverified states still return JSON. Issue #5321.
