### Browser sign-in for organization licensing

- **Added**: Separate browser account sessions for licensing, with a second-factor form, organization selection, and private exports. Issue #4936.
- **Changed**: Licensing uses operator credentials by default. Shared server credentials require explicit configuration. Issue #4936. The symbol guard records intentional rendering-import removals (#5219). Boundary tests verify malformed replies, expired sessions, and secret clearing (#5220).
- **Fixed**: MSP discovery requires an MSP grant (#5185). Downloads require complete validation (#5192). Repeated sign-in preserves the active session (#5208). Comparison preserves optional-field defaults (#5214). Cancellation tests wait until the worker accepts the export request (#5221).
- **Security**: Shared file routes exclude private operator files (#5195). Successful sign-in preserves the address failure limit (#5210). Lifecycle logs omit account identifiers (#5216) and report cleanup failures without exception text (#5218). Login refusals use a fixed log event (#5225). Email validation uses linear string checks (#5224).
