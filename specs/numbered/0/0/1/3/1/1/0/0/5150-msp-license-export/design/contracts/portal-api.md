# Contract: portal API for license history

Blueprint: `licensing_comparison_bp`. The routes live in
`src/interfaces/portals/licensing_comparison/export/history/routes.py`.

## Page

`GET /license-history`

- Returns the HTML page. Status 200 when the Mist session exists. Status 503 when it does not.
- Controls and their `data-testid` values:

| Control | `data-testid` |
| - | - |
| Page root | `license-history-root` |
| Organization list | `history-organization-list` |
| One checkbox per organization | `history-org-checkbox` with `data-org-id` |
| Select all | `history-select-all` |
| Clear selection | `history-clear-all` |
| Preview count | `history-selected-count` |
| Preview names | `history-selected-names` |
| Export button | `history-export-button` |
| Result list | `history-download-list` |
| One download link per file | `history-download-link` with `data-format` |
| Status message | `history-status` |

- Link to the page from the licensing comparison page with `data-testid="license-history-link"`.

## Organization list

`GET /api/license-comparison/organizations` (existing endpoint). The page reuses it.

## Export

`POST /api/license-history/export`

Request body (JSON):

```json
{ "organization_ids": ["org-1", "org-2"], "formats": ["json", "yaml", "csv"] }
```

- `organization_ids` absent or `null`: all discovered organizations.
- `organization_ids: []`: HTTP 400.
- An ID not in discovery: HTTP 403, no SDK call for that request.
- `formats` absent: all three formats.

Response 200:

```json
{
  "organization_count": 2,
  "files": [
    {"format": "json", "filename": "mist_org_license_history_20261216T000000Z_1a2b3c4d.json",
     "bytes": 1234, "url": "/api/license-history/download/mist_org_license_history_20261216T000000Z_1a2b3c4d.json"}
  ],
  "discovery_errors": []
}
```

Errors return `{"error": "<generic text>"}` with the status from the service.
The CSRF token header `X-CSRFToken` is required, as on the existing comparison export.

## Download

`GET /api/license-history/download/<filename>`

- The filename must match `mist_org_license_history_\d{8}T\d{6}Z_[0-9a-f]{8}\.(json|yaml|csv)`.
  Any other name returns HTTP 404.
- The path resolves through `DataBrowserService.resolve_safe_path`. A missing file returns HTTP 404.
- The response is an attachment with the matching MIME type.

## Security rules

- Authentication: the page sits in the existing portal. The routes do not add a second login.
- Authorization: the export accepts only IDs from discovery on the server.
- Path ownership: the server generates the file name and confines the path to the data directory.
- Output: a failure returns a generic message. Exception text stays in the log only after redaction
  at the logging boundary.
