### Container DNS preflight runs with the image Python

- **Fixed**: The container start runs the DNS preflight with the image Python, so a missing interpreter no longer skips the name resolution repair. Issue #5488.
- **Changed**: A blank `DNS_FALLBACK_SERVERS` turns the repair off, and each start writes one `[DNS]` result line. Issue #5488.
