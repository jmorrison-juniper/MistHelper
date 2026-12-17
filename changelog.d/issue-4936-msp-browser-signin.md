### Browser sign-in for organization licensing

- **Added**: Separate browser account sessions for licensing, with a second-factor form, organization selection, and private exports. Issue #4936.
- **Changed**: Licensing uses operator credentials by default. Shared server credentials require explicit configuration. Issue #4936.
- **Fixed**: MSP discovery requires an MSP grant (#5185). Downloads require complete validation (#5192). Repeated sign-in preserves the active session (#5208). Comparison preserves optional-field defaults (#5214).
- **Security**: Shared file routes exclude private operator files (#5195). Successful sign-in preserves the address failure limit (#5210). Lifecycle logs omit account identifiers (#5216) and report cleanup failures without exception text (#5218).
- **Changed**: The symbol guard records two intentional rendering-import removals without changing the route behavior (#5219).
