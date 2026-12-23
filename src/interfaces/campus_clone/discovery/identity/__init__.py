"""Read the administrator identity and the MSP grants with one read-only request.

The package calls only the Mist SDK read function `getSelf`, which sends GET /api/v1/self. It never
calls a write function. It validates the HTTP status, the administrator ID, the privilege list, and
each MSP grant. It never fills a missing value with a guessed value.

A successful result proves only that one response, with HTTP 200, reported these privileges. It does
not prove operator session binding, inventory completeness, destination authorization, or write
safety. The result lists those limits in `not_proven`.

The `schema` package holds the typed records, the error type, and the protocols. The `rules`
package holds the checks. The `behavior` package holds the reader and the response validator, and it
imports only `schema`. The `composition` module is the only module that wires the concrete classes
to the Mist SDK read function.
"""
