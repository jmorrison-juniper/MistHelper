"""Discover the organizations that one MSP account manages with read-only requests.

The package calls only the Mist SDK read function `listMspOrgs`, which sends GET
/api/v1/msps/{msp_id}/orgs. It never calls a write function. It validates the MSP ID, the HTTP
status, the response body, each organization ID, and each organization name. It reports missing
metadata as missing and never fills it with a guessed value.

A successful result validates each page against the declared paging headers and reads only
validated same-MSP continuations. It does not prove a consistent snapshot, write authorization,
or source and destination membership. The result lists its limits in `not_proven`.
The reader refuses a page limit above 1,000, a page number above 1,000, or a total above 100,000.

The `schema` package holds the typed records, the error type, and the protocols. The `rules`
package holds the checks. The `behavior` package holds the reader and the validator, and it
imports only `schema`. The `composition` module is the only module that wires the concrete
classes to the Mist SDK read function.
"""
