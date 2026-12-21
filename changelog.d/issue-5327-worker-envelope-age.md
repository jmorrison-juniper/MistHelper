### WAN worker snapshot collection age

- **Fixed**: The WAN dashboard stops showing a worker snapshot 86,400 seconds after collection. The limit applies to Redis and process-local memory. A future collection time is unavailable. Issue #5327.
