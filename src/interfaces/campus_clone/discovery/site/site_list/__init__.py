"""Discover the sites of one organization with bounded, read-only, page-by-page requests.

The reader calls only the Mist SDK read function `listOrgSites`, which sends GET
/api/v1/orgs/{org_id}/sites with the `limit` and `page` query parameters. It never calls a write
function, and it never follows a `next` link that the server supplies. It requests only the page
numbers that the paging headers imply.

The paging headers `X-Page-Total`, `X-Page-Limit`, and `X-Page-Page` must be present and must hold
plain decimal digits. Each page must match the requested page number and page size. Each page must
hold exactly the number of entries that the headers imply. Each entry must carry a site ID and an
organization ID that matches the requested organization. A missing, malformed, inconsistent, or
excess value raises `SiteDiscoveryError`. The module never truncates a result.

A successful result proves only that the listed pages were read with HTTP 200 and that their
headers agreed. It does not prove a consistent snapshot, write authorization, or site-level
permission. The result lists those limits in `not_proven`.

The `schema` package holds immutable data shapes, constants, and protocols. The `rules` package
holds checks. The `behavior` package holds the page validator and the reader, and each receives
its collaborators through its constructor. Behavior modules never import each other or the rules.
The `composition` module is the only place that names the concrete classes together and connects
them to the Mist SDK. Import each concrete name from the submodule that defines it.
"""
