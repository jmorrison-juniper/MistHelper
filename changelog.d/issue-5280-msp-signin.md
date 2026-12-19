### Licensing account sign-in

- **Fixed**: The licensing sign-in keeps the session open for the second-factor challenge and aligns the cloud selector. Issue #5280.
- **Fixed**: Sign-out reports `cleanup_failed` while a challenge release is open or failed, and runs a failed release again. Issue #5288.
- **Fixed**: Operator cookies use the configured portal port. A sign-out on one port cannot delete cookies from another port. Issue #5297.
- **Fixed**: Sign-out cancels an in-flight sign-in before a late reply can create a session or challenge. Issue #5289.
