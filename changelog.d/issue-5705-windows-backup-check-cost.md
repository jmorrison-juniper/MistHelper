### Faster Windows firmware policy restores

- **Fixed**: Restores on Windows load the security libraries once per process and check the source once before each write. Checksum bytes and every ACL, reparse-point, no-follow, and freshness check stay unchanged. Issue #5705.
