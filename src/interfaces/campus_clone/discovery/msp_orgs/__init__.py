"""Discover the organizations that one MSP account manages with one read-only request.

The package calls only the Mist SDK read function `listMspOrgs`, which sends GET
/api/v1/msps/{msp_id}/orgs. It never calls a write function. It validates the MSP ID, the HTTP
status, the response body, each organization ID, and each organization name. It reports missing
metadata as missing and never fills it with a guessed value.

A successful result proves only that one response, with HTTP 200 and no next-page marker, listed
these organizations. It does not prove pagination completeness, a consistent snapshot, write
authorization, or source and destination membership. The result lists those limits in
`not_proven`.

The `schema` package holds the typed records, the error type, and the protocols. The `rules`
package holds the checks. The `behavior` package holds the reader and the validator, and it
imports only `schema`. The `composition` module is the only module that wires the concrete
classes to the Mist SDK read function.
"""
