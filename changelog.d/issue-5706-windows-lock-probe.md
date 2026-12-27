### Firmware policy job locks on Windows

- **Fixed**: Status polls and settings writes no longer stop with a permission error when another worker holds a lock on Windows. A status poll waits for the lock to clear. A second settings writer receives the existing message that another writer is active. Issue #5706.
