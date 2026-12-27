# Source comparison and end-to-end contract

## Independently supported gateway discovery fields

T060 uses the gateway already returned by the existing `listOrgDevicesStats` discovery call.
That call requests one selected organization, site, and gateway MAC. The existing cache retains its response under `insights.gateway`.
The local OpenAPI `stats_gateway` schema defines `cpu_stat` and `memory_stat`.
Their referenced `usage` fields are percentages. `uptime` is elapsed device time since boot in seconds.
`last_seen` is when Mist observed the gateway in epoch seconds, not a CPU or memory sample timestamp.
Display only supplied non-negative finite numbers, retaining zero without rounding.
No documented upper percentage bound is added. Do not calculate usage from idle time or combine HA-node statistics.
Require an exact organization/site/MAC match and `type="gateway"`. An absent or invalid field remains explicitly unavailable.
Keep these discovery fields outside hourly history, raw samples, cached-observation CSV, and availability calculations.
Complete port/peer counts, device-metric history, source layout equivalence, and full P36-P37 acceptance remain unverified.

## Site input and independent rectangle examination

T059 records fourteen additional private source observation/action entries, not fourteen successful test assertions.
The source selector callback reads dictionary fields `id` and `name`.
Its constructor accepts `DimSite` records, and the production loader also assigns those records.
The initial independent fixture followed that model contract. The selector returned no options.
This is a verified mismatch between source component contracts, not proof of every deployed configuration.

A declared private scenario replaced only the provider's site collection with independently authored dictionaries.
The original source, callbacks, methods, and fixtures stayed unchanged.
Three synthetic choices appeared in name order: Synthetic Empty, Synthetic North, and Synthetic South.
A fourth synthetic row without an identifier was absent from the choices.
Each choice activated without changing the overview URL or filtering the other overview panels.
The control was a native button with `tabindex="-1"`.
After explicit focus, ArrowDown, Home, and Enter selected Synthetic Empty.
This does not prove ordinary Tab accessibility or a complete organization inventory.

Both source overview charts rejected the selected-site call before obtaining measurements.
`DashboardDataProvider.get_gateway_port_timeseries()` reported missing `device_mac` and `port_id`.
`DashboardDataProvider.get_vpn_peer_timeseries()` reported missing `device_mac` and `peer_mac`.
The original callback supplies only site and time arguments. The existing provider requires the additional identity arguments.
The resulting error titles contained no plotted observations.
Do not fabricate default gateway, port, peer, or aggregate scope to conceal this failure.
The private server log retains the exact error messages.

The first two browser attempts used incorrect descendant focus locators.
A direct DOM inspection identified the actual root button. The corrected driver completed the examination.
The container verified denied egress before imports, read-only mounts, no credential variables, and no published ports.
External browser requests and cloud/clipboard actions remained disabled.
The exact container and loopback relay stopped after the review.
Evidence remains private under `test-artifacts/wan-performance/original-review/runtime/`.
Files include `browser-site-selector.json`, both first-attempt JSON files, `t059-source-selector-complete.log`, and `original-selector-server.log`.
Source option and before/after captures remain private. No protected material entered the destination.

T059 independently selects visible retained point centers inside inclusive rectangular plot bounds.
Four keyboard inputs use percentages of the current plot, not metric values.
Reversed pointer drags use the same validated bounds. Pointer coordinates clamp to the plot edges.
Pointer percentages use 0.001 percentage-point precision to avoid browser coordinate noise. No measurement value is rounded.
Escape and pointer cancellation clear the gesture. A canceled gesture produces no partial result.
The selected list preserves the exact existing metric, unit, UTC bucket, and collection time within the displayed identity.
Measured zero remains selectable. Missing values and hours remain in the unchanged table.
Other figures remain unchanged. UTC or visibility changes clear the geometric selection.
Invalid or reversed keyboard bounds preserve the previous valid selection and produce an explicit error.
No aggregate, polygon interpretation, extra query, storage change, or invented metric is introduced.

The interaction inventory has no further justified measurement or external-service increment from this examination.
Site names and complete inventory need a destination cache contract before use.
Region, ranking, capacity, SLE interpretation, weighted quality, and long-term history retain their existing evidence gates.
Cloud upload, generated links, and clipboard continuation still require prohibited external-service interaction.
Rectangle selection does not complete source chart or visual equivalence.

## Authorized original runtime examination

T054 executed the pinned original at `2d1c2199fa1e31c129ef1e051c5389349a207785`.
The later user grant permits isolated execution and internal captures, not protected implementation or asset imports.
It supersedes earlier unexecuted or rights-blocked observations below.
Original tests and independent operator scenarios remain separate.
The full original suite passed 137 tests with five warnings and no skips.
The final read-only source/harness run took 8.51 seconds.
No live Mist, Redis, Snowflake, production launcher, or production store was used.

The review recorded 101 observation/action entries across three browser passes, not 101 successful assertions.
The first 60-entry pass includes a fixture-shape HTTP 500 and three driver/control failures.
The next 22 entries correct SLE setup and region clicking and inspect chart controls.
The last 19 entries use populated independent SLE data, table controls, keyboard focus, and actual chart state changes.
The final pass was repeated with a read-only harness.
Private captures use 1280x900, 1440x1100, and 390x844 viewports.
Public theme CSS was served locally. External browser requests and Google Fonts were blocked.
This is not a pixel-equivalence baseline or complete production integration proof.

| Record | Source rows | Executed action and result | Limit |
| --- | --- | --- | --- |
| R01 | P01-P04, P38, P42, P48 | Overview, gateway, encoded port, and peer pages rendered. Gateway/port/peer links and browser history worked. | Source identity mapping and every live field are not accepted. |
| R02 | P29-P32 | All four ranges were selected on overview, port, and peer. Auto-refresh toggled. A coordinate click selected a region and exposed its breadcrumb. | Selecting a label does not prove complete range data. The site dropdown exposed no choices with the production-shaped `DimSite` collection. |
| R03 | P25, P27, P35, P38 | Gateway ports advanced to another page. SLE filtering committed with Enter. Three CSV downloads contained 10 congestion rows, seven alerts, and one degraded site. | Gateway sort controls were absent. Exported fields and ranking are source observations, not accepted SDK semantics. |
| R04 | P33-P34 | Corrected independent SLE data rendered summary/histogram charts, two classifier entries, seven gateways, seven interfaces, and one peer. Return navigation worked. | Source minute/percentage labels and classifier calculations do not establish API units or valid formulas. |
| R05 | P27, P33-P34 | Gateway/interface SLE tables changed lexical order and advanced from five rows to two. The peer filter removed its row. | Gateway/interface inputs are page controls, not column filters. A one-row peer table cannot prove meaningful sorting. |
| R06 | P28, P39, P43, P45 | Overview, gateway, port, and peer chart inventories were captured. Port zoom changed axes, reset restored them, pan changed mode, and a box drag changed bounds. PNG download succeeded. Later legend and sharing outcomes appear below. | The first legend attempts hit the toolbar. Later pointer examination separates native access from temporary overlay changes. |
| R07 | P21-P23, P40, P45 | Missing detail and partial-peer cases rendered unavailable text alongside zero-shaped fields or gauges. Empty/loading scenarios showed loading text. | These defaults are not valid destination measurement semantics. The cache-metadata stale scenario did not establish a complete source stale-state contract. |
| R08 | P20, P28, P49-P50 | Desktop/narrow captures, 120 Tab presses across four pages, original test results, and destination browser assertions were recorded separately. | Narrow overview/gateway/port captures overflowed. Peer did not. Focus traversal is not proof that every chart is keyboard-operable. |

Evidence root: `test-artifacts/wan-performance/original-review/runtime/`.
The original logs are `original-tests-initial.log`, `original-tests-final-isolation.log`, and `original-tests-readonly-harness.log`.
Browser records are `browser-observations-first-cycle.json`, `browser-followup.json`, and `browser-remaining.json`.
Screenshots, three CSVs, and `original-native-plot-download.png` remain private ignored evidence.
The initial SLE 500 came from the independent harness's incorrect summary shape, not an established application defect.
An SVG locator could not click the region through Plotly's overlay. Real pointer coordinates resolved that driver limitation.
The final harness corrected its impacted-table response keys before populated table examination.
None of these setup corrections changed the original checkout or entered the product.
No source implementation, fixture, screenshot, or protected asset entered tracked destination files.

### Current interaction coverage and remaining work

T056-T057 complete the requested bounded T012/T032/T036 interaction increments.
Retained plots provide independent bounded zoom, UTC movement, reset, pointer/keyboard point inspection, and local PNG download.
Raw SLE gateway results provide independent text sorting and five-row display pages without API pagination or score ordering.
Failing tests preceded implementation. Eleven new browser cases cover three viewports, boundaries, failures, and no-script access.
The exact table, values, units, missing states, tenant/route scope, and API/history request counts remain unchanged.
These independent controls do not establish complete source visual, audience, or interaction equivalence.

### Later legend and sharing examination

T058 records 76 additional observation/action entries across five final private JSON files, not 76 successful assertions.
The same source revision ran with network mode `none`, read-only source/harness mounts, zero inherited credential variables, and no published ports.
The driver verified loopback-only interfaces and denied IPv4/IPv6 egress before imports.
The existing restricted relay used loopback port 9642. Browser requests outside that relay were blocked or served from cached public CSS.
No cloud request, source-data submission, system clipboard write, or production call occurred.

Seven visible source legends received real pointer actions.
Four had reachable native coordinates: overview utilization trends, overview throughput, gateway CPU/memory, and peer quality.
Gateway bandwidth, port bandwidth, and the SLE summary needed a temporary browser-only toolbar pointer override.

All seven changed the first visible trace to `legendonly` and restored it.
Double-click isolated the first trace in six multi-legend charts and restored the other traces.
The SLE summary's other traces remained visible. Do not generalize its double-click behavior.
The temporary toolbar style was restored after each examination.

Six inactive overview plots remained hidden during SLE detail inspection and were not treated as accessible controls.
The first SLE driver tried to scroll an inactive chart. Its timeout is a driver failure, not an established source defect.

All twelve accessible chart sharing menus displayed a Plotly Cloud upload warning.
Cancel closed each menu. Confirm attempted `https://cloud.plotly.com/newchart` through the locally intercepted `window.open`.
The Plotly Cloud and Plotly attribution anchors were activated with navigation prevented.
The five detail gauges exposed no sharing control.

No accessible menu exposed a copy control, and the clipboard stubs recorded no call.
Cloud account creation, upload, generated-link copying, and external-page behavior cannot run under the no-external-service boundary.
Do not fabricate a cloud response or treat a local interception as a successful upload.

Overview Box Select and Lasso Select changed the actual layout modes to `select` and `lasso`.
Both recorded eight selected synthetic bar indices.
The captured events reported rectangular ranges without a lasso-point payload, so polygon-specific semantics remain unverified.
Autoscale and reset were also activated. These observations do not establish distribution or aggregation formulas.
Previously verified navigation, ranges, refresh toggles, table actions, CSV downloads, and missing-state scenarios remain separate evidence.
The model-based site collection exposed no choices during this earlier pass.
T059 now records the expected dictionary shape, populated control behavior, and rejected chart identity calls above.

Final evidence files under `test-artifacts/wan-performance/original-review/runtime/`:
`browser-controls.json`, `browser-sle-controls.json`, `browser-external-controls.json`, `browser-share-matrix.json`, and `browser-sle-share-matrix.json`.
Their matching logs preserve exact commands and outcomes. First-attempt files preserve the inactive-chart and selection-driver limitations.
Legend before/hidden/restored captures and sharing-menu captures remain private.
The original container and relay stopped. Exact temporary container, volume, network, and listener checks were empty.
The original 137-test cycle was not repeated because neither original source nor source dependencies changed.
No protected implementation, fixture, asset, or screenshot entered the product.

T058 adds an independent visibility button to each destination retained metric/unit plot.
Four new browser cases cover three viewports and an image-load race.
They preserve the other metric plot, measured zero, missing reasons, exact table, UTC view, and request count.
The PNG identifies hidden points and keeps its annotation consistent with the captured image during later interactions.
The no-script regression keeps static points visible and the new control disabled.
This is not a multi-series source legend, cloud sharing, source visual equivalence, or a data filter.

Region aggregates, role/failover ranking, SLE score meanings, and source-equivalent quality statistics still need exact contracts.
Real historical inventory, 13-month history, retention/capacity/completeness, and backfill still lack proof.
Live production dependency testing and hosted/owner acceptance remain outside this local assignment.
Keep issue #4200 open and the publication hold unchanged.

## Latest independent destination coverage

T056 adds plot controls that operate only on existing rendered observations.
`test_browser_retained_plot_controls_are_local_and_keyboard_accessible` exercises pointer selection, keyboard zoom, bounded movement, reset, and actual PNG downloads.
The three viewport cases check 1x-to-8x limits, both UTC boundaries, preserved exact values, image dimensions, and no additional requests.
The selector and persistent readout preserve hour-bucket and collection-time distinctions.
An empty visible interval reports its visible-point count without fabricating a zero.
`test_browser_retained_png_failure_remains_explicit` verifies null encoding, restored controls, and the unchanged exact table.
The existing CSP rejects blob image sources. The renderer uses its permitted local data-image path without weakening the policy.
The no-script case leaves static points and exact values available.

T057 adds display-only controls over the one validated raw SLE response.
`test_browser_sle_local_sorting_and_display_pages` checks every text column, both directions, stable ties, response-order restoration, and five-to-two pagination.
The three viewport cases preserve missing numeric values, zero, partial labels, site/metric scope, and exactly two mocked SDK calls.
Separate cases check empty/full page boundaries and all rows remaining accessible without JavaScript.
Source-equivalent SLE filtering, metric ranking, classifiers, and interface/application/peer impacts remain unverified.

T055 adds independently designed discrete plots to the retained views.
`test_retained_plots_preserve_gaps_zero_missing_values_and_unit_boundaries` verifies bucket offsets, measured zero, absent metrics, and exact unit groups.
Constant and extreme finite values have separate regression cases.
Unavailable or entirely missing values produce no fabricated points.
`test_retained_plot_renders_present_values_without_missing_value_zeros` proves the existing one-read scope and no raw reads or writes.
The three-viewport retained-window browser journey verifies visible plots, exact values, absent connecting lines, and responsive layout.
The plot uses collection metadata and UTC bucket positions, not invented source metric timestamps.
This is a destination-only projection view, not source chart equivalence.

T052 adds exact cached-site navigation, not a complete site catalog or source-equivalent selector.
`test_cached_site_csv_cannot_include_other_cached_sites` verifies selected-site export scope.
Unknown and case-sensitive site identifiers have separate route assertions.

T053 adds independent `6h`, `12h`, `24h`, and `7d` UTC views for one full detail identity.
Each half-open interval ends before the current UTC hour and reads at most 168 retained hourly projections.
`test_retained_view_reads_exact_identity_without_filling_missing_hours` exercises actual temporary SQLite boundary reads.
`test_retained_view_rejects_invalid_repository_results` rejects duplicate, foreign, synthetic, and out-of-window records.
`test_retained_peer_window_refuses_ambiguous_path_scope` proves ambiguous peer routes cannot read arbitrary history.
Route tests distinguish empty data, missing stores, and failed reads without sample reads, writes, or API requests.
Organization and site aggregate windows remain explicitly unavailable. They do not fan out across identities.
The current-cache table and its CSV export remain independent of the selected retained window.
`test_browser_cached_site_and_retained_window_journey` covers site, gateway, port, peer, and overview navigation at all three viewports.
The mobile assertion reproduced unwrapped peer-identity overflow. Text wrapping repairs it without changing identifiers.
These views do not calculate aggregates, infer elapsed coverage, interpolate, or backfill missing hours.
Bucket presence never proves measurement completeness, healthy service, source time semantics, or source parity.

The independent SLE page supersedes the earlier evidence-only SLE assessment below.
It does not establish source parity.
The detailed inventory preserves its frozen destination observations.
The [current acceptance audit](../../analysis.md) records later controls and their remaining source-equivalence gaps.
`test_sle_get_is_cache_only_and_post_uses_supported_signature` proves cached-site scope and the installed SDK argument shape.
`test_sle_uses_actual_refresh_lease_without_releasing_cooldown` exercises the actual lease class with a mocked Redis client.
This is protocol evidence, not proof of two real processes or live Redis.
HTTP 403, 429, and 500 responses remain errors. A lost lease prevents the second API request.
Disabled metrics and foreign sites cannot trigger an impacted-gateway request.
Malformed rows, non-finite numbers, mismatched metrics, and oversized pages fail explicitly.
SLE duration units, aggregation, historical coverage, and response completeness remain unverified.

`test_browser_sle_explicit_inspection` exercises the independent form, results, unknown-unit labels, partial-page message, and return navigation.
`test_browser_cached_table_controls` exercises pagination, filtering, lexical sorting, and CSV download.
Both run at 1440x1100, 1280x800, and 390x844, with document overflow assertions.
These are destination usability checks, not protected source screenshots or visual comparisons.

`test_table_filter_keeps_full_scoped_history_and_csv_identity` separates table filtering from detail history and CSV scope.
`test_table_paginates_and_exports_all_matching_rows` verifies a complete cached export across display pages.
Formula-prefix tests preserve numeric values and neutralize dangerous text.
`test_cached_controls_preserve_scope_and_reject_foreign_cache` rejects another organization's cache.

`test_peer_mos_summary_preserves_retained_missing_units` stores old and new hours in temporary SQLite before summary calculation.
It covers either input order, same-day hours, cross-day merges, and documented summary units.
The route regression verifies a displayed score after an earlier missing unknown-unit record.
Incompatible measured units still fail. Old records remain unchanged.

## Inventory rules

Create one row for each visible element, action, metric, state, and navigation transition.
Use source documentation, page definitions, tests, and runtime observations only where permitted.
Pin every source reference to the reviewed commit.
Map rows to destination selectors and assertions. Do not mark a page complete because it loads.

| Journey | Source route | Required comparison subjects |
| --- | --- | --- |
| Overview | `/` | Scope filters, site/circuit summaries, ranking, status indicators, charts, tables, detail links |
| Gateway | `/gateway/{gateway}?site_id={site}` | Identity, health, WAN ports, peer paths, breadcrumbs, scope preservation |
| WAN port | `/port/{site}/{encoded-port}?gateway_id={gateway}` | Encoded identity, utilization, receive/transmit bandwidth, capacity, history |
| VPN peer | `/vpn/{site}/{encoded-peer}` | Peer identity, loss, latency, jitter, tunnel details, missing history |

The [source and destination discovery](discovery.md) records 15 surface groups, static call paths, and SDK incompatibilities.
P01-P20 are seed rows. P21-P50 expand those rows across every reviewed static surface, including explicit unknowns and test gaps.
The inventory is complete only for the inspected static evidence. Runtime and visual acceptance remain unverified.

Destination routes may differ but must preserve tested equivalent identifiers and navigation.
The gateway identifier representation requires explicit source-to-destination mapping, not an assumed UUID/MAC substitution.

## Functional comparison

Cover metric units, precision, ordering, thresholds, window controls, filters, defaults, sorting, pagination, drilldowns, and exports if source evidence establishes them.
Also cover refresh, loading, empty, stale, error, denied-access, and unavailable-contract states.
Inventory source behavior before deciding which optional controls exist.
Every source TODO receives a separate desired-goal row, not a completed-feature row.

## Visual comparison

Review navigation structure, page hierarchy, KPI order, panel grouping, chart axes, legends, colors, labels, tables, spacing, and typography.
Record each intentional MistHelper adaptation with its reason and approval.
At 1440-by-1100, every required layout region must have a reviewed equivalent.
At destination narrow viewports, controls must remain reachable without overlapping text or hidden actions.
No pixel-difference threshold is defined until permissible source captures and a stable rendering baseline exist.

## Evidence safety

Do not copy proprietary code, screenshots, or fixtures without written rights.
Do not launch the source with live credentials, Snowflake, Redis, background workers, or public ports.
A future approved source preview must block external requests and collection and use independently authored data.
Source and destination runs must remain isolated.
Do not add a second product service to enable comparison.
Without permitted source runtime evidence, report descriptive comparison only and leave runtime visual parity blocked.

## Data and transport gates

Before each new live feature, record exact supported SDK method and explicit arguments.
Verify response units, timestamps, pagination, scope, rate limits, and 4xx/5xx behavior with independent test inputs.
Do not use generic insights or peer search as proof of explicit peer time-series support.
Record scope and timestamp limitations of current snapshots.
No new direct HTTP transport is authorized.

### Verified organization-stat fields

The installed SDK exposes `searchOrgSwOrGwPorts` with `device_type`, `mac`, `port_id`, `limit`, and `search_after`.
The `stats_gateway_port` schema defines scalar `loss`, `jitter`, and `latency` fields without units or metric timestamps.
Store those port values as raw poll samples and do not assign units.

The installed SDK exposes `searchOrgPeerPathStats` with gateway, site, type, time-bound, duration, limit, and cursor filters.
It does not expose a peer-port filter, so filter the returned bounded rows by the full peer identity.
The `vpn_peer_stat` schema defines scalar `loss` in percent and `latency` and `jitter` in milliseconds.
The schema bounds MOS from zero through five and gives `last_seen` as peer observation time. An out-of-range score is unknown and counted, not clamped.
These bounds do not define quality categories, metric sample time, or historical aggregation.
Store each selected peer scalar at poll time and keep `last_seen` separate.
Reject duplicate rows for one full peer identity because the schema gives no metric timestamp.
These contracts support current scalar samples, not source time series, complete history, or backfill.

### Verified gateway insight fields

The installed SDK exposes `getSiteInsightMetricsForGateway(mist_session, site_id, device_id, metrics, ...)`.
Request `rx_bps` and `tx_bps` in separate calls.
The OpenAPI response field `response_device_metrics.results` contains string or integer values.
The `rt` field contains string timestamps aligned by array index with `results`.
The schema does not require `rt`, so a missing or misaligned timestamp cannot become a historical sample.
Preserve the API timestamp as sample time and keep collection time as separate poll metadata.
Do not infer sample values, units, or coverage when the response omits required evidence.

### Existing refresh and isolation prerequisites

The existing live service reads the server-selected organization and admitted API session.
The request ledger accounts for each send against the authentication fingerprint and organization.
Its configured ceiling is 5,000 requests per hour, and a configured Redis outage fails closed.
Each snapshot endpoint reads at most five pages of 100 rows and marks partial coverage.
The refresh lease lasts 300 seconds, and the snapshot cache expires after 3,600 seconds.
These limits describe the current integration and do not prove complete inventory or justify a new retry policy.
Keep synthetic test fixtures out of operator pages, collection, live storage, and live status.

## Selected gateway refresh contract

A selected gateway refresh collects one gateway through shared admission. It writes that gateway's hourly history before it stores anything.
It then stores the gateway's own current snapshot for one hour. It does not replace the organization snapshot or any other gateway entry.
The gateway page and the port and peer validators read the gateway entry first. They use the organization snapshot when no gateway entry exists.
The gateway page names its source. It shows the selected gateway's current snapshot or the organization snapshot.
An organization refresh publishes the organization snapshot and leaves each gateway entry unchanged.
A selected port or peer row that the current Mist window does not return produces HTTP 503. The portal logs the error and saves no history.
Issue #4795 covers the reverse replacement case and the gateway history read. Issue #5684 covers the HTTP 503 mapping. Issue #5681 covers the MOS policy. Issue #5685 covers the complexity repair.

## Browser acceptance

Complete overview to gateway to port to gateway to peer to overview.
Test direct links, browser back, query preservation, invalid scope, empty data, stale data, and error states.
Assert stable selectors for navigation, filters, cards, charts, tables, and detail links.
Synthetic tests assert zero collection calls and no live-store writes.
Mocked live tests assert authorization before collection and bounded refresh across concurrent users.
Retain destination screenshots and traces with secret redaction.
Every required comparison row must reference a passing assertion or remain explicitly blocked.

## Seed inventory

This table completes the static inventory tasks T003 and T007-T010 for the reviewed documents, pages, and tests.
It does not establish runtime acceptance or source visual approval.
All source references below use revision `2d1c2199fa1e31c129ef1e051c5389349a207785`.
Earlier destination observations use product revision `1a408c9511d8b32662d201068f2f54196f643450`.
Documented means described by source documentation, not runtime-verified.
Goal means requested in ProjectGoals, not proven completed behavior.
Each row still needs exact source locations, destination assertions, and a reviewer decision.

| Row | Source reference and classification | Destination evidence | Remaining acceptance task |
| --- | --- | --- | --- |
| P01 | docs/screens.md: overview, documented | `overview.html`, `wan-overview` | T007, T011 |
| P02 | docs/screens.md: gateway health/ports/peers, documented | `gateway.html`, `wan-gateway` | T008, T011 |
| P03 | docs/screens.md: encoded port and bandwidth, documented | `port.html`, `wan-port` | T009, T011 |
| P04 | docs/screens.md: encoded peer and tunnel details, documented | `vpn_peer.html`, `wan-peer` | T010, T011 |
| P05 | ProjectGoals.md: current utilization and configurable top-N, goal | `wan-top-congested-circuits` exists in offline overview | T013-T014, T019-T022 |
| P06 | ProjectGoals.md: thresholds and overrides, goal | Threshold observation and duration sections exist in `live.html` | T013-T016 |
| P07 | ProjectGoals.md: continuous/cumulative duration, goal | `wan-live-congestion-duration` is sample-based | T015-T016 |
| P08 | ProjectGoals.md: status/flaps/availability, goal | `wan-live-link-event-summary` exists; coverage unverified | T017-T018 |
| P09 | ProjectGoals.md: primary/secondary failure, goal | Role mapping and comparison unverified | T019-T022 |
| P10 | ProjectGoals.md: loss/latency/jitter statistics, goal | Peer scalar units are verified; poll-time samples do not prove source time-series parity | T023-T024 |
| P11 | TODO.md: peer and port time-series collection; method bodies also exist but remain unverified | Supported organization-stat filters and response fields are verified; no source time-series or peer-port query exists | T003-T004, T023 |
| P12 | ProjectGoals.md: SLE health scores and trends, goal | Source-to-destination field/score mapping unverified | T025-T026 |
| P13 | ProjectGoals.md: SLE impacts and classifiers, goal | Required drilldown chain unverified | T025-T026 |
| P14 | ProjectGoals.md: region/site/circuit/hour dimensions, goal | Region/role effective-time mapping unverified | T013, T027-T028 |
| P15 | ProjectGoals.md: 3h/12h/24h and calendar windows, goal | `wan-calendar-summaries` exists; requested coverage unverified | T027-T028 |
| P16 | ProjectGoals.md: 13-month history, goal | Retention/backfill/completeness unverified | T029-T030 |
| P17 | ProjectGoals.md: executive/engineering/SLE views, goal | Audience parity unverified | T031-T032 |
| P18 | ProjectGoals.md: exportable top-offender tables, goal | Export behavior unverified | T003, T031-T032 |
| P19 | ProjectGoals.md: region-to-site-to-circuit drilldown, goal | Complete navigation chain unverified | T007-T012, T031-T032 |
| P20 | docs/screens.md: synthetic captures at 1440-by-1100, documented | Destination synthetic pages were removed; visual approval absent | T033-T036 |

For P01-P04, enumerate every control rather than using one page row as acceptance.
The detailed rows below use pinned documentation, active page definitions, source test names, and destination assertions.
They classify a visible source surface separately from a completed source behavior.
No source image, fixture, or code was copied.

## Detailed source-to-destination inventory

Source references use revision `2d1c2199fa1e31c129ef1e051c5389349a207785`.
Destination behavior uses the candidate source at `d7a706d71cf13661cf33e5b4a96ddafd79b6b67b`.
Destination test names identify independent synthetic or mocked assertions.
They do not establish source runtime behavior or visual parity.

| Row | Source evidence and classification | Visible item, action, metric, state, or transition | Destination selector and assertion | Decision |
| --- | --- | --- | --- | --- |
| P21 | D01, active overview code | Site health summary | `wan-overview-status`, `wan-overview-kpis`; offline route tests | Synthetic content only. Population and denominator remain unknown. |
| P22 | D01, active overview code | Gateway state, circuit summary, and failovers | `wan-overview-kpis`, `wan-top-congested-circuits`; live state tests | Live snapshots exist. Historical failover behavior remains unverified. |
| P23 | D01, D03, active overview code | Current alerts and degraded sites | `wan-active-alerts`, `wan-sle-degraded-sites`; removed offline route tests | Selectors existed in the removed synthetic preview. Scope and alert rules remain unknown. |
| P24 | D02, active overview code | Ranked table with rank, site, port, speed, utilization, and status | `wan-top-congested-circuits`, `wan-gateway-link`, `wan-port-link` | Destination renders a synthetic table and links. Ranking and precision are not accepted. |
| P25 | D02, active overview code | Ten-row pagination | `wan-table-next`, `wan-table-previous`; cached page tests | Independent ten-row cached pages exist. Source ranking-table equivalence remains unverified. |
| P26 | D03, active overview code | Alert and degraded-SLE tables | `wan-active-alerts`, `wan-sle-degraded-sites` | Synthetic panels exist. Live SLE data is not established. |
| P27 | D03, active overview code | SLE table sorting and filtering | `wan-sle-sort`, `wan-sle-direction`, `wan-sle-page`; cached identity filter | Independent raw SLE text sorting/display pages and cached filtering exist. SLE peer filtering and full source equivalence remain unverified. |
| P28 | D04, active overview code | Region, utilization, trends, throughput, gateway bandwidth, and VPN quality charts | Synthetic chart selectors plus retained point, rectangle, zoom/reset, and PNG controls | Independent retained plots and rectangular selection preserve exact units and gaps. Source aggregate chart semantics and visual equivalence remain unverified. |
| P29 | D05, active overview code | Site selector | `wan-cached-site`, exact cached-site route, and scoped browser tests | Independent cached-site choices exist. Three source dictionary choices were exercised. Source charts rejected missing identity arguments. Complete inventory and source equivalence remain unverified. |
| P30 | D05, active overview code | 6-hour, 12-hour, 24-hour, and 7-day range controls with a 24-hour default | `wan-retained-selection` and four-range route/browser tests | Independent retained UTC views exist for one identity. Source aggregation, time semantics, and default-view equivalence remain unverified. |
| P31 | D05, D15, active overview code | Overview auto-refresh and status interval | `wan-site-controls`; background worker tests | Source intervals are 60 and 10 seconds. Destination worker uses bounded 300-second refresh and 10-second lease retry. |
| P32 | D06, active route code | Region-to-site-to-circuit drilldown and breadcrumbs | Cached organization/site/gateway/port/peer links and selected-window browser journeys | Independent scoped site/detail navigation exists. Region routing and source navigation equivalence remain unverified. |
| P33 | D07, active overview code | SLE summary, histogram, and classifiers | `wan-live-sle-link`, `wan-sle-site`, `wan-sle-metric`, and bounded request tests | Independent catalog-validated inspection exists. Source scores, histograms, classifier calculations, and equivalence remain unverified. |
| P34 | D07, active overview code | Impacted gateways, interfaces, applications, and peers | `wan-sle-results`, `wan-sle-coverage`, local text sorting, and display-page controls | Bounded raw gateway inspection exists. Other entity impacts, unknown units, and source-specific semantics remain unverified. |
| P35 | D08, active overview code | CSV export for congestion, alerts, and degraded SLE | `wan-table-export`, scoped CSV/formula/browser tests | Independent cached-observation CSV exists. Three source downloads were observed privately. Export/report equivalence remains unverified. |
| P36 | D09, active gateway page | Gateway ID, site, status, and last-seen time | `wan-gateway-health`, `wan-gateway-kpis`, `wan-gateway-statistics` | T060 displays scoped cached gateway observation time as UTC and exact epoch seconds. It is not a metric timestamp or availability proof. Source status and time equivalence remain unverified. |
| P37 | D09, active gateway page | Port and peer counts, CPU, memory, and uptime | `wan-gateway-statistics`, `wan-port-table`, `wan-peer-table` | T060 displays documented cached CPU/memory percentages and device uptime in seconds. Complete port/peer counts, device metric history, HA interpretation, and source equivalence remain unverified. |
| P38 | D10, active gateway page | WAN-port and VPN-peer tables and detail links | `wan-port-table`, `wan-peer-table`, `wan-port-link`, `wan-peer-link` | Synthetic navigation is tested. Full identity and source row coverage remain unverified. |
| P39 | D10, active gateway page | Gateway bandwidth and device-metric charts with 24-hour coverage | Synthetic gateway chart plus independent retained plots, point/zoom/PNG controls | Scoped retained projections and controls exist. Source device-metric equivalence and complete 24-hour coverage remain unverified. |
| P40 | D11, active port page | Port status and utilization gauge | `wan-port-kpis`, `wan-port-gauges` | Offline values are synthetic. The live scalar contract does not establish utilization units. |
| P41 | D11, active port page | Current statistics and port configuration | `wan-port-current-statistics`, `wan-port-configuration` | Synthetic panels exist. Capacity, role, provider, address, and MTU mappings remain unverified. |
| P42 | D11, active route code | Encoded interface path and gateway/site query scope | `/wan-performance/port/{site}/{encoded-port}`; `test_port_route_preserves_an_encoded_slash_and_bandwidth_units` | Encoded slash preservation and fixture scope have offline assertions. Source and live field parity remain open. |
| P43 | D12, active port page | Receive and transmit bandwidth history | Offline port charts plus independent retained plots and local controls | Verified retained values have independent plots. Source historical methods, complete rate history, and equivalence remain unsupported. |
| P44 | D12, active port page | Unicast, multicast, broadcast, drops, and CRC counters | `wan-port-packet-statistics`, `wan-port-error-counters`; destination-only `wan-calendar-summaries` | Synthetic panels exist. Counter semantics and any source equivalent for calendar summaries remain unknown. |
| P45 | D13, active peer page | Loss, latency, jitter, and MOS gauges and history | Peer preview selectors plus unit-separated retained plots and local controls | Scalar units and MOS bounds are documented. Independent retained plots exist. MOS categories, quality weighting, source history, and parity remain unknown. |
| P46 | D14, active peer page | Peer path identity, addresses, type, tunnel name, and MTU | `wan-peer-details` | Synthetic fields exist. The live response does not verify each source field. |
| P47 | D14, active peer page | Uptime, bytes, and packets | `wan-peer-statistics` | Synthetic fields exist. Live field contracts and counter semantics remain unknown. |
| P48 | D14, active route code | Peer route and tunnel-path identity | Live peer links include site, MAC, and path key. Offline peer route tests cover site and MAC. | Full path identity is retained in live scope. The source field mapping remains unverified. |
| P49 | `tests/test_detail_pages.py:217-366`, source test intent | Populated, missing, raising-provider, gateway lookup, duplicate-peer, and encoded-link cases | Original JUnit and independent destination route tests | Initial static inspection was superseded by T054. All eleven detail-page tests passed within the 137-test isolated source cycle. Destination data stays independently authored. |
| P50 | `tests/test_views.py:48-347`, source test intent | Ranking, availability ranking, chronic offenders, current alerts, and serialized fields | Original JUnit and independent destination live/offline tests | T054 passed twelve view tests: seven ranking, four current-state, and one serialization case. These tests do not establish SDK portability or destination ranking/availability parity. |

### Audience requirements for T031

These are goals in `ProjectGoals.md`, not proof of completed source behavior.
The destination selectors identify available preview content only.

| Audience | Source goal | Destination inventory | Decision |
| --- | --- | --- | --- |
| Executive | Trends, top offenders, and SLE health scores | `wan-overview-trends`, `wan-top-congested-circuits`, `wan-sle-degraded-sites` | Map the goal. Audience controls, approved rankings, and live SLE scores are absent. |
| Engineering | Live congestion and quality, circuit drilldown, availability, flaps, and chronic offenders | Live snapshot routes, `wan-port-link`, `wan-peer-link`, and `wan-calendar-summaries` | Current snapshots and navigation exist. Historical availability and chronic ranking remain unknown. |
| SLE health | Gateway, application, and WAN-link scores with impact analysis | `wan-sle-degraded-sites` | No verified score mapping, filters, or impact drilldown exists. |

### Descriptive layout inventory for T034

The source screen guide documents four synthetic routes and a 1440-by-1100 capture.
It names a Bootstrap DARKLY theme and disables the production CDN during capture.
Source captures were not opened, copied, or compared because written rights are absent.

| Subject | Pinned source evidence | Destination observation | Status |
| --- | --- | --- | --- |
| Page hierarchy | `docs/screens.md`, Overview, Gateway, WAN port, and VPN peer | Overview, gateway, port, and peer sections use stable page selectors | Descriptive mapping only. No visual approval exists. |
| Colors and type | `docs/screens.md`; source theme is Darkly | Page CSS defines dark panels, pink accents, cyan values, muted text, and a clamped heading size | Source style values and pixel comparison remain unknown. |
| Charts | D04, D10, D12, and D13 | SVG charts use grid lines, axes, series, reference lines, labels, and legends | Source axis and color equivalence is not established. |
| Tables | D02, D03, D08, D10, D11, and D12 | Destination panels use responsive tables. Source pagination, sorting, filters, and exports lack equivalent controls. | Behavior differences are listed above. |
| Responsive layout | Source capture documents 1440-by-1100 only | Destination CSS uses 1100, 760, and 480 pixel breakpoints | Source narrow-screen behavior is unknown. Destination tests cover 1440 and 390 pixels. |
| Keyboard and overlap | Source visual evidence is unavailable | Offline browser tests tab to links, activate them, check selectors, and reject overlapping regions | Destination behavior is tested. Source comparison remains blocked. |

### Shared refresh and Redis evidence for T037-T039

These bounds are observed in MistHelper code and tests.
They do not authorize a new request rate or prove source scheduling parity.

## Original-application exploration plan

The renewed request requires original-application execution, not only a static inventory.
Source runtime and capture rights remain unverified. Every row below is unexecuted.
Use independently authored data after rights approval and a verified outbound network block.
Record each observed result and retained evidence beside its comparison row.

| Surface | Required interactions and states | Existing implementation tasks |
| --- | --- | --- |
| Overview | Select every site and time range. Toggle refresh. Follow health, circuit, region, gateway, and alert links. Check empty and failed states. | T007, T011-T012, T021-T022 |
| Tables and reports | Sort and filter each column. Traverse first, last, and empty pages. Export each supported table. Verify selected scope and spreadsheet-safe text. | T019-T022, T031-T032 |
| Charts | Hover each series. Select and reset ranges. Toggle legends. Compare empty, partial, missing, and stale series without inferred coverage. | T013-T016, T023-T024, T027-T028 |
| Region and site | Traverse region, site, circuit, and breadcrumb links. Verify reverse navigation, selected time, and absent membership. | T012-T014, T027-T028 |
| Gateway | Inspect identity, CPU, memory, uptime, port and peer tables, bandwidth, and device charts. Follow every detail link. | T008, T011-T012, T021 |
| Encoded port | Inspect status, capacity, role, utilization, configuration, rates, packet counters, and errors. Test encoded slashes and invalid scope. | T009, T014-T022 |
| VPN peer | Inspect path identity, quality, MOS, tunnel details, counters, uptime, and history. Separate observed values from unavailable metric timestamps. | T010, T023-T024 |
| SLE | Inspect summaries, histograms, classifiers, impacted entities, and each detail transition. Verify scope, units, errors, and absent contracts. | T025-T026 |
| Accessibility | Traverse each control with Tab and activate it with Enter. Use browser Back and Forward. Repeat all three documented viewport sizes. | T034-T036, T040-T042 |
| Refresh and failures | Repeat refresh, induce read and store failures, verify stale labels, and stop all workers. Do not initialize production clients. | T037-T042 |

For each interaction, record the initial state, action, visible result, local request, error, and evidence path.
A visible button without a working callback is a failed or unavailable option.
Do not translate source defaults or fallback zeros into accepted measurement contracts.
Implement verified differences with failing independent tests through the existing task pairs.
Keep rights, data semantics, historical acceptance, and publication as separate decisions.

### Supported SLE gateway drilldown candidate

The installed SDK exposes `sites.sle.listSiteSleImpactedGateways`.
Its arguments are session, site ID, scope, scope ID, metric, optional start, end, duration, and classifier.
The bundled OpenAPI restricts this operation to `scope="site"`.
Use the site ID as scope ID and obtain metric names from `sites.sle.listSiteSlesMetrics`.
That catalog returns separate `supported` and `enabled` arrays.
Do not treat example metric names as enabled for every site.

An independent mocked SDK call verified the gateway URL and explicit start, end, and classifier forwarding.
It returned the mock response unchanged and made no network request.
This proves SDK request construction only, not application authorization, response validation, or error handling.

The impacted-gateway response includes gateway identity fields, degraded, total, duration, and pagination metadata.
Its example does not establish duration units, score normalization, historical completeness, or source-equivalent drilldown behavior.
The SDK signature provides no page or limit argument despite response pagination fields.
Do not claim complete results or implement guessed pagination arguments.
T025 can use this supported entry point for further field-contract verification.
T026 still requires approved interpretation, scoped response validation, failure tests, and source comparison before presentation wiring.

The separate `sites.stats.getSiteGatewayMetrics(session, site_id)` returns configuration-success and version-compliance scores.
It is not the historical bandwidth operation assumed by the source wrapper.
The absent `sites.insights.getSiteGatewayMetrics` symbol must not be replaced with this unrelated stats call.

| Behavior | Current MistHelper policy | Evidence |
| --- | --- | --- |
| Worker ownership | One organization key uses atomic `NX` acquisition and a 600-second lease. Renew and release scripts compare the owner token. | `test_background_refresh.py::test_worker_threads_follow_shared_organization_lease_protocol`, `test_worker_does_not_release_a_lease_after_ownership_changes` |
| Contention retry | A worker retries a denied lease after 10 seconds. A successful owner refreshes every 300 seconds. | `test_worker_retries_lease_acquisition_after_the_configured_wait`; constants in `background_refresh.py` |
| Refresh failure | The worker logs the failure and continues its bounded schedule. The test stops it after one failed refresh. | `test_worker_refresh_failure_stops_cleanly` |
| Optional worker | The portal starts the worker only when shared request admission and history are available. No local-lock fallback starts API collection. | `test_portal_starts_worker_with_shared_admission_and_history`, `test_portal_skips_worker_when_shared_admission_is_disabled` |
| Request admission | A rolling 5,000-request-per-hour limit is scoped to the authentication fingerprint and organization. Redis failure rejects the request. | `test_request_admission.py`; existing E8 evidence |
| Selected refresh lease | The organization-scoped lease lasts 300 seconds. Ownership and remaining TTL are checked before collection. | `test_refresh_store.py::test_only_one_org_refresh_wins`, `test_expired_or_replaced_lease_refuses_next_call` |
| Snapshot cache | Live snapshots use an organization key and a 3,600-second TTL. Synthetic or wrong-organization content is rejected. | `test_refresh_store.py::test_cache_keys_are_separate_and_preserve_provenance`, `test_synthetic_or_wrong_org_cannot_be_cached` |
| Bounded reads | Each snapshot endpoint reads at most five pages of 100 rows and marks partial coverage. | `snapshot_client.py`; partial-coverage unit tests |
| Stale and error states | Cached live pages show stale state. Redis, API, and missing-history failures do not become success-shaped empty data. | `test_wan_performance_live.py::test_all_live_journeys_read_cache_without_live_calls`, stale and failure cases |

No verified refresh-policy failure requires a production-code repair.
The tests above prove bounded ownership, retry, and failure behavior with mocks.
They do not use a production Redis store or a live Mist session.

## Window, weighting, and coverage contract (T027)

Source evidence is the source research reported to the coordinator at MistWANPerformance `2d1c2199fa1e31c129ef1e051c5389349a207785`, MistCircuitStats-Redis `0652fa79a81f6a52f5d19cee07eeee769579d7a0`, and MistCircuitStats `24f57f653953e2e3984d617909ad5d224f5a64e2`. Source behavior was not re-read in this worktree. No live Mist read or simulated data supports this section.

| Topic | Destination contract | Source status | Evidence |
|---|---|---|---|
| Canonical hour | UTC hour bucket start (`hour_start_utc`) | Source assigns the hour at processing time (reported) | `snapshot_records.py` `_port` and `_peer` |
| Short windows | 6h, 12h, 24h, and 7d half-open UTC views that end before the current UTC hour, reading at most 168 hourly projections | Source docs name 3h, 12h, and 24h; the live UI offers 6h, 12h, 24h, and 168h; the 3h aggregator has no caller (reported) | Lines 203 and 204 above |
| Threshold | Strictly above: `value > threshold`. Equality does not exceed. | Source code uses `>=`; source docs say "above" (reported) | `domain/summary.py` `_count`; `presentation/inspection/windows.py` `_runs`; `live.html` |
| Congestion duration | Six complete 10-minute samples per hour. Minutes equal the count times 10. Otherwise unknown. | Source one-hour resolution is 300 seconds or 600 seconds (reported conflict) | `collection/snapshot_client.py` `_congestion_metric` |
| Missing values | Unknown remains unknown. No 100 placeholder. Missing hours break a run. | Source reports availability 100 for no data (reported) | Lines 319 and 525 above; `live.html` |
| Weighting | No region, site, or circuit weighted aggregate is published | Source uses record-weighted means, a maximum per circuit, and an equal-weight fleet mean (reported) | Lines 168 and 209 above |
| Daily, weekly, and monthly coverage | Complete-hour counts. Missing hours stay uncovered. | Source rollups have no coverage field, and some weight unequal days equally (reported) | `domain/summary.py` `ThresholdObservations` and `CongestionDurations` |
| History span | No 13-month claim. Retention remains unverified. | Source Redis TTL is 31 days, which conflicts with a 13-month claim (reported) | Line 169 above |
| Labels | UTC labels for retained windows and plots | Source browser times show local time without a zone label (reported) | Lines 55, 196, and 203 above |

### Source verification pass (T013 and T027)

This pass read pinned clones of MistWANPerformance `2d1c2199fa1e31c129ef1e051c5389349a207785` and MistCircuitStats `24f57f653953e2e3984d617909ad5d224f5a64e2`. It used no live Mist request, no simulated data, and no copied source code. Rows marked "reported" keep that status unless this section confirms them.

Verified source behavior:

- Canonical hour: utilization uses the processing-time hour (`run_dashboard.py:654`). Peer quality uses the collection window end (`src/collectors/quality_collector.py`, `end_time.strftime`). The two conventions differ.
- Threshold: `CircuitUtilizationRecord.is_above_threshold` and the circuit counters use `>=` (`src/models/facts.py`, `src/dashboard/data_provider.py:1108-1117`). The docs say "above" (`ProjectGoals.md:159`).
- Weighting: region and site summaries average records (`data_provider.py:751`). The circuit summary uses the maximum per circuit. The fleet average gives each circuit equal weight (`data_provider.py:1108-1117`, `1148-1150`).
- Rollup weighting: weekly and monthly utilization averages the daily averages with equal weight, whatever the number of hours in each day (`src/aggregators/time_aggregator.py:108-110`). The weekly and monthly p95 is the maximum of the daily p95 values, not a percentile of the combined data (`time_aggregator.py:112`).
- Missing values: aggregates publish `None` when no samples exist (`time_aggregator.py:98-101`, `484-487`). The ranking view publishes `100.0` for `None` and for `0.0` (`src/views/rankings.py:397`). The destination contract forbids both.
- Consecutive runs: a run resets only on a present sample below the threshold. A missing hour does not break a run (`time_aggregator.py:514-525`). Cumulative hours count present records only (`time_aggregator.py:527-533`).
- Percentiles: three implementations exist. The aggregator interpolates linearly (`time_aggregator.py:39-62`). The KPI calculator uses index `int(n * 0.95)` (`src/calculators/kpi_calculator.py:244-247`, `538-539`). Quality statistics use the same index for 20 or more samples and the maximum below 20 (`src/collectors/quality_collector.py:293-301`).
- Capacity and units: the source converts Mbps speed and bits-per-second rates to a percentage, uses the larger of receive and transmit, and caps the result at 100 (`run_dashboard.py:393-406`). A speed of zero or less returns `0.0` (`run_dashboard.py:393-394`).
- Region: the source assigns the first site group (`run_dashboard.py:135-139`, `445-449`, `889-893`, `1070-1075`) and labels a missing group `Unassigned`. Summaries join the current site map and label a missing region `Unknown` (`data_provider.py:59`, `751`, `927`). The utilization record stores no region, so a later region change applies to stored history.
- Role: the source sets `primary` when `"0"` appears in the port identifier and `secondary` otherwise (`run_dashboard.py:774`). It stores no role effective time. Summaries count the current run's circuits.
- History span: the Redis history TTL is 31 days (MistWANPerformance `cache/redis_cache.py:89`, under its `src` directory). History reads default to that span (`cache/redis_cache.py:757`). The docs claim 13 months (`docs/operations.md:201`, `233`).
- Backfill: the source uses the word "backfill" only for never-collected sites in the SLE refresh (MistWANPerformance `cache/background_refresh.py:835-841`, under its `src` directory). This pass found no historical backfill.
- One-hour sample: MistCircuitStats uses a 10-minute, or 600-second, sample for its one-hour view (`docs/guide.md:821`, `854`, `tests/test_time_windows.py:28`). Its specification records a 14-day API retention limit for one-hour data (`specs/001-wan-insights-metrics/spec.md:129`). This pass found no 300-second one-hour sample.
- Peer-quality sampling: the source reads `loss_samples`, `jitter_samples`, and `latency_samples`, with single-value fallbacks. Its own comment says the field names depend on the API response (`quality_collector.py`, `_create_quality_record_from_wan_interface`). The fallbacks use `or`, which turns a measured zero into a missing value.
- Server labels: some server strings carry a UTC label (`src/dashboard/app.py:1572`, `2691`). The browser-time report is not verified in this pass.

Remaining gaps keep T027 open:

- The one-hour sample interval needs source-equivalence evidence for the 300-second claim.
- The contract must choose either equal-weight daily averages or coverage-aware weighting.
- The contract must choose one p95 method.
- The contract must choose one bucket-label convention for processing time and window end.
- The contract must decide whether a consecutive run bridges missing hours, as the source does, or breaks at a missing hour, as the destination does.

Each gap needs source-equivalence evidence or an approved product contract. The destination keeps its fail-closed defaults until then. Product decisions requested: the threshold boundary (`>=` as in code, or strictly above as in the docs), the p95 method, the weighting for rollups, the role definition, and whether consecutive runs bridge missing hours.

## Capacity, units, threshold, region, and role contract (T013)

The source evidence is the pinned MistWANPerformance clone described above. The destination evidence is the current worktree.

| Item | Source behavior | Destination behavior | Result |
|---|---|---|---|
| Units | Port speed is in Mbps. Receive and transmit rates are in bits per second. The source converts both to a percentage (`run_dashboard.py:376-406`). | A destination test asserts Mbps speed conversion from bits-per-second rates (`tests/unit/wan_performance/test_snapshot_records.py:292-305`). | Matches the documented units. |
| Absent or zero capacity | A speed of zero or less returns `0.0` (`run_dashboard.py:393-394`). | Absent, zero, negative, boolean, string, fractional, and infinite speeds keep utilization unknown (`test_snapshot_records.py:307-316`). | Conflict. The destination keeps unknown as the contract requires. |
| Utilization cap | The source caps utilization at `100.0` (`run_dashboard.py:405-406`). | Not verified in this pass. | Unverified. |
| Threshold boundary | `>=` in code (`src/models/facts.py`, `data_provider.py:1108-1117`). The docs say "above" (`ProjectGoals.md:159`). | Strictly above (`value > threshold`). | Conflict. Owner decision requested. |
| Region membership | The first site group is the region. A missing group is `Unassigned` in the fetch path and `Unknown` in the summary path (`run_dashboard.py:135-139`, `data_provider.py:59`, `751`). | Region comes only from operator declarations (`src/interfaces/wan_performance/integration/record_codec.py:95-100`). No site-group mapping was found. | Not source-equivalent. |
| Role effective times | The source derives `primary` or `secondary` from `"0"` in the port identifier (`run_dashboard.py:774`). It stores no effective time. | Role comes only from operator declarations (`record_codec.py:95-100`). The declaration keys hold no effective time. | No source effective-time history exists. The destination has no equivalent history. |


## Event, flap, availability, ranking, and failover contract (T017 and T019)

The source evidence is the pinned MistWANPerformance clone described above. The destination evidence is the current worktree. The destination flap rule changed in this pass to count state changes, as the source does (#5666).

| Item | Source behavior | Destination behavior | Result |
|---|---|---|---|
| Event types | An event type that contains `UP` is an up transition. One that contains `DOWN` is a down transition. Other types are ignored (`src/collectors/status_collector.py`, `_calculate_from_events`). | The destination requests `GW_PORT_UP`, `GW_PORT_DOWN`, `GW_WAN_UP`, and `GW_WAN_DOWN`, and maps each to up or down (`collection/snapshot_client.py`, `_status_events`). | Both select the same four state changes. The source matches substrings, so it can accept other names. Other source names are not established. |
| Transition ordering | Events are sorted by timestamp before interval math (`_calculate_from_events`). | Events are sorted by timestamp in `_status_events` (`snapshot_client.py`). | Matches. |
| Duplicate handling | No removal. A repeated state extends that state and adds no flap (`_calculate_from_events`). | Every event row is kept. `_transition_count` adds a flap only when the state changes (`snapshot_client.py`). | Matches after the fix for #5666. |
| Flap counting | A flap is a change from one known state to the other. The first known state is not a flap (`_calculate_from_events`). | `_transition_count` uses the same rule. Regression tests cover one change, a repeated state, alternating states, and one event (`tests/unit/wan_performance/test_gateway_insights.py`). | Matches after the fix. Before the fix, the destination counted each event, so DOWN then UP gave 2. |
| Leading interval | Time before the first event belongs to neither state (`_calculate_from_events`). | Time before the first event stays unknown, and `coverage_fraction` shows the observed share (`_complete_status_metrics`, `test_gateway_insights.py`). | The denominator matches the observed time. The destination also reports coverage. |
| No events | The whole window takes the current status (the branch before `_calculate_from_events` in `status_collector.py`). | The current known state fills the hour only when no events exist and its observation falls inside the selected hour. Unknown or outside-hour state stays unknown (`_complete_status_metrics`). | The fallback matches. The destination keeps unknown explicit. |
| Minute truncation | Up and down minutes use `int(seconds / 60)` separately, so totals can differ from the window (`status_collector.py`). | Minutes keep fractional values and coverage (`_complete_status_metrics`). | The destination keeps more precision. The source truncation is not copied. |
| Availability denominator | `up / (up + down) * 100`. Circuits with no observed minutes produce no value (`src/aggregators/time_aggregator.py:480-489`, `src/views/rankings.py:216-224`). | `_observed_percent` returns `round(up / (up + down) * 100, 2)`, or no value when the total is zero (`src/interfaces/wan_performance/domain/summary.py`). | The denominator matches observed minutes. Rounding differs: the destination rounds to 2 decimals and the source to 4. |
| Flap totals | The source sums per-hour transition counts (`time_aggregator.py:480-482`). | `LinkEventSummaries` sums flap counts from complete event hours (`summary.py`). | Matches after the fix. Flaps stay unknown when no complete hour exists. |
| Failover event | A circuit is in failover when its most recent failover-related event is `failover` (`src/views/current_state.py:300-314`). | None found. The destination WAN package has no failover event classification. | Source-only. Owner decision required before a destination failover view. |
| Site failover count | A site is in failover when its primary is down and its secondary is up. A missing primary status counts as up, and a missing secondary status counts as down. Both defaults suppress the count (`src/dashboard/data_provider.py`, `get_active_failover_count`). | None found. | Source-only. The asymmetric defaults conflict with fail-closed unknown handling. |
| Status recency | The count uses the last status record per circuit in input order, although the comment says most recent (`get_active_failover_count`). | Not applicable. | Source ordering is not checked against timestamps. |
| Roles | The source produces `primary` or `secondary` only. Unknown role does not exist (`run_dashboard.py:774`). | Roles come only from operator declarations (`integration/record_codec.py:95-100`). Unknown role blocks role aggregation. | Conflict. The destination keeps unknown. |
| Ranking scope | Availability and flap rankings are per circuit. Region ranking uses region-level aggregates (`src/views/rankings.py`). | Observation ranking covers one cached or retained population with an exact metric and unit (`presentation/inspection/reports.py`). | Different scope. The destination has no circuit or region ranking. |
| Ties | Python stable sorting keeps input order for equal values (`rankings.py:227-228`, `278`). | Observation ranking tie behavior is not verified in this pass. | Source tie behavior is verified. Destination tie behavior remains open. |
| Top-N limit | The source slices the sorted list to N (`rankings.py:227-228`, `278`). | The destination displays at most 20 ranked observations (`presentation/templates/wan_performance/live.html`). | Different limit. The source limit is not copied. |
| Region ranking default | The region ranking maps `None` and `0.0` availability to `100.0` (`rankings.py:397`). | The destination forbids a 100 default (T027). | Conflict. The destination keeps unknown. |

Results and decisions. T017 is verified for the event rules, and the flap rule is corrected. The owner decisions that remain are the asymmetric failover defaults, the two failover definitions, the role heuristic, and the ranking default. T019 verifies the source behavior and records that the destination has no failover classification and no circuit or region ranking. T020 stays blocked until the owner decides whether those views enter the destination.

## Decision record for open source assumptions (2026-12-23)

The coordinator directed this record. Each decision uses source behavior first. An existing requirement decides a case where source behavior would show a value that the source does not observe. Source evidence is the pinned MistWANPerformance clone at `2d1c2199fa1e31c129ef1e051c5389349a207785` and the pinned MistCircuitStats clone at `24f57f653953e2e3984d617909ad5d224f5a64e2`.

| Assumption | Decision | Basis | Status |
|---|---|---|---|
| Hourly sample versus avg, max, and p95 | Utilization keeps one UTC hour from six aligned 10-minute samples. Quality statistics use avg, max, and p95 over the samples in the window. | MistWANPerformance writes one processing-hour utilization record (`run_dashboard.py:654`, `782-790`). Its quality statistics use the samples in the window (`quality_collector.py:282-303`). One sample cannot support p95 or congestion minutes, so the one-hour view keeps the six-sample design. | Resolved. |
| Threshold boundary, `>=` versus "above" | A value exactly at the threshold counts as at or above it. This applies to congestion minutes, threshold instants, and observation counts. | MistWANPerformance uses `>=` in `facts.py` `is_above_threshold`, in the circuit counters of `data_provider.py` (`1108-1117`), and in the run and cumulative counters of `time_aggregator.py` (`514-533`). The docs say "above", but the displayed counts follow the code. MistCircuitStats has no utilization threshold comparison. Its threshold terms belong to Application Health SLE. | Resolved and implemented. Tests are in `test_threshold_boundary.py`. |
| p95 method | Use the source index method, `int(n * 0.95)`, with the maximum below 20 samples. The destination raw-sample statistic already uses this method. | Source quality statistics use it (`quality_collector.py:293-301`). Source persists these p95 values. The destination nearest-rank statistic on the inspection page has no source counterpart. | Resolved for raw samples. Replacing the nearest-rank label on the inspection page is a follow-up. |
| Utilization window p95 | No source-displayed method is established. | The source linear-interpolation p95 (`time_aggregator.py:39-62`) has no runtime caller. | Owner decision. |
| Rollup weighting | Do not publish an equal-weight average over days with missing hours. Show observed and expected hours with each rollup. | The source gives each day equal weight and takes the maximum of daily p95 values (`time_aggregator.py:108-112`). The existing requirement keeps missing hours uncovered. The destination already reports observed and expected hours. | Resolved. |
| Consecutive runs across missing hours | A missing hour breaks a run. | The source bridges missing hours (`time_aggregator.py:514-525`). Bridging counts unknown hours as observed duration, which the unknown-value rule forbids. Tests cover this case. | Resolved. |
| Availability for no data | Publish unknown, not 100. | The source aggregates publish `None` (`time_aggregator.py:98-101`, `484-487`). Its ranking maps missing and zero availability to 100 (`rankings.py:397`), which fabricates a value. The existing requirement forbids a 100 placeholder. | Resolved. |
| Region source | Region comes only from operator declarations with UTC effective bounds. A missing declaration is Unknown. | The source joins the current site-group map at summary time (`data_provider.py:751`, `927`). A later change would rewrite stored history. | Resolved. |
| One-hour sample interval, 300 s versus 600 s | Use 600 seconds. | MistCircuitStats documents and tests a 10-minute sample for its one-hour view (`docs/guide.md:821`, `854`, `tests/test_time_windows.py:28`). No 300-second one-hour sample was found. | Resolved. |
| Bucket start versus window end | Store every value under its UTC hour bucket start. Keep the collection time as separate metadata. | The source mixes processing-time and window-end labels (`run_dashboard.py:654`, `quality_collector.py`). The existing destination contract uses `hour_start_utc`. | Resolved. |
| Zero or absent capacity | Utilization stays unknown. | The source returns `0.0` for a speed of zero or less (`run_dashboard.py:393-394`), which would show an unknown capacity as 0%. The existing requirement and tests keep it unknown. | Resolved. |
| Utilization cap at 100 | Pending. The source caps at 100 (`run_dashboard.py:405-406`), and the destination behavior is not verified in this pass. | The source docstring documents a 0-to-100 range. | Open verification. |
| Role definition | Roles come only from operator declarations. Unknown role blocks role aggregation. | The source heuristic `"0" in port_id` (`run_dashboard.py:774`) marks every port with a zero digit as primary. It does not identify a role. | Resolved. |
| Failover definition | If a failover view is added, use the event-based definition: the most recent failover or recovery event per circuit. | The status-based site count applies missing-status defaults that hide failover (`data_provider.py` `get_active_failover_count`). The event definition uses observed events (`current_state.py:300-314`). | Definition resolved. Adding the view is an owner decision. |
| Ranking defaults | Keep the bounded observation ranking with exact metric and unit. Do not copy the 100 default. | Source region ranking defaults missing and zero availability to 100 (`rankings.py:397`). | Defaults resolved. Circuit or region ranking scope is an owner decision. |
| Event types and leading interval | Use the four exact port event types. Time before the first event stays unknown with coverage. | Source substring matching and its silent leading-interval exclusion are not copied. The destination reports coverage. | Resolved. |
| Flap rule | Count state changes between known states. | Source `status_collector.py` counts state changes. | Resolved and implemented (#5666). |

Owner decisions that remain: the utilization window p95 method, the failover view and circuit or region ranking scope, and the utilization cap at 100 if the owner wants source equivalence there.

## Source-scope update for four remaining assumptions (2026-12-23)

The coordinator asked for MistCircuitStats evidence first. Read-only clones were taken at `24f57f653953e2e3984d617909ad5d224f5a64e2` (MistCircuitStats) and `2d1c2199fa1e31c129ef1e051c5389349a207785` (MistWANPerformance). No live Mist request and no simulated data were used.

| Item | Source evidence | Destination change | Status |
|---|---|---|---|
| Utilization ceiling | MistWANPerformance `run_dashboard.py` `calculate_utilization_pct` caps at 100 (lines 405-406), and the runtime collector calls it. | `snapshot_records.py` `PortSnapshotMetrics._utilization` and `snapshot_client.py` `GatewayInsights._utilization_value` cap at 100. Raw rates are unchanged. Missing or invalid values stay unknown. Tests: `test_snapshot_records.py` cap case and `test_gateway_insights.py::test_utilization_is_capped_at_the_source_ceiling`. | Implemented. |
| Window p95 | MistCircuitStats has no p95, percentile, or quantile code in any tracked file. MistWANPerformance `time_aggregator.py` lines 39-62 interpolate between neighbors at index `(n-1)*p/100`. The rolling-window path has no runtime caller. | Retained window statistics (`presentation/inspection/windows.py`, `ObservationStatistics._linear_p95`) use the same linear method. It is computed exactly with `Fraction` and converted once, with no rounding. Tests: `test_calendar_summaries.py` exact cases, including `1e-310` and `1e308`. The E2E label reads "p95 (linear)". | Implemented on retained window samples. The source runtime does not display this method, so this limit is recorded. |
| Failover view | MistWANPerformance defines `FailoverEventRecord` (`models/facts.py`) and consumes it (`current_state.py` lines 300-314). No code constructs it, and `update_failovers` has no caller, so the event-based list stays empty. The live source failover count is status-based (`data_provider.py` `get_active_failover_count`: primary down and secondary up) and uses the port-identifier role heuristic. MistCircuitStats has no failover code. | Not implemented. | Blocked. The source event path is never populated, so no event-based view can be copied as observed behavior. Human decision requested. |
| Circuit and region rankings | MistWANPerformance `src/views/rankings.py` defines availability, flap, and region ranking functions. Their only callers are tests (`tests/test_views.py`). MistCircuitStats has no ranking code. | Not implemented. | Blocked. No runtime source UI caller exists for these rankings. Human decision requested. |

## Interval coverage and runs (T015)

- Coverage: observed hours divided by expected hours for the period. `CalendarSummaries` reports both values. A missing hour is unknown, not zero.
- Gaps: a missing or unknown hour is not counted as observed. It breaks any consecutive run.
- Continuous runs: the longest sequence of adjacent observed hours at or above the threshold. Adjacency means exactly one UTC hour between points (`domain/summary.py` `_count`, `presentation/inspection/windows.py` `_runs`).
- Cumulative duration: the count of observed hours at or above the threshold, with each hour counted once. It is not an elapsed-time estimate.
- Configurable thresholds: an integer from 0 through 100 (`live.html` range input, `windows.py` validation, default 80). The threshold applies to percentage metrics only.
- Evidence: `test_calendar_summaries.py` and `test_threshold_boundary.py`.

## Source-only inventory counts and worker surface (2026-12-23)

The coordinator reported these values from a same-session browser capture of the source page. This worktree did not reproduce that capture, so the values are reported observations, not verified results. The pinned MistCircuitStats-Redis clone at `0652fa79a81f6a52f5d19cee07eeee769579d7a0` shows how each value is computed. No code or asset was copied. MistCircuitStats-Redis stays outside migration scope unless the user authorizes it.

| Metric | Source behavior | Destination status | Decision |
|---|---|---|---|
| Sites (48) | `redis_cache.py` lines 790-792 count the cached list from `get_sites()`. Line 807 publishes the count as `sites_count`. The page displays it at `templates/index.html` line 1165. | The destination caches the authorized organization site list (`src/interfaces/portals/wan_dashboard/services/__init__.py` line 456). No site total appears in the WAN Performance views searched. | Not copied as a Mist inventory total. The source value counts cached sites, not the complete organization inventory. Owner decision if a total is required. |
| VPN peers (58) | `redis_cache.py` lines 755-767 sum the peer rows in every cached VPN entry. Line 808 publishes the sum as `vpn_peers_count`. The total depends on which gateways are cached. | Per-gateway and per-port VPN path counts exist (`src/interfaces/wan_performance/presentation/inspection/table.py` lines 340-418). No organization-wide VPN total was found. | Not copied as a total. It is a cache-row total, not an organization total. Owner decision if a total is required. |
| Profiles (9) and templates (8) | `redis_cache.py` lines 796-797 list `mist:profiles:*` and `mist:templates:*` keys. Lines 810-811 publish their lengths. The counts are key counts, which can differ from the number of Mist objects. | None found in the WAN Performance source tree. | Not copied. Outside migration scope. |
| Insights (169) | `redis_cache.py` line 795 lists `mist:insights:*` keys. Line 809 publishes their count. The key format is `mist:insights:{gateway_id}:{port_id}` (`.github/copilot-instructions.md` line 52), so the count is a count of gateway-port keys, not of individual insight records. | None found in the WAN Performance source tree. | Not copied. Outside migration scope. |
| Worker status Running | `redis_cache.py` line 660 reads `mist:metadata:worker_status`. `templates/index.html` lines 1110-1111 show the capitalized stored status, with `idle` as the default. | The WAN worker reports a disabled reason only when settings disable it (`src/interfaces/portals/wan_dashboard/services/worker.py` line 305). The coordinator observed a live refresh fail with `http_unknown` at sites with zero completed pages, which the coordinator traced to the container DNS path. | Blocked by the DNS blocker. The destination must not present the source worker status as its own state. |
| Stale snapshot | Not a source metric. | The coordinator observed a stale-snapshot label after the failed refresh. | Keep the label visible. No new behavior is claimed. |
| Synthetic card | Owned by PR #5405. | Not edited in this PR. | Outside this PR's files. |

Limit: the counts above are reported observations, and this worktree did not verify them live. In the views searched, the destination does not publish the sites, VPN peer, profile, template, or insight counts as Mist totals.

## Required assertion matrix

| Scenario | Required assertion | Evidence destination |
| --- | --- | --- |
| Four-way navigation | Correct identity, query preservation, back navigation, and return path | Offline browser tests |
| Synthetic fixtures | Test-only; no operator page shows fixture data | Fixture unit tests and `test_wan_performance_no_preview.py` |
| Authorized live mode | Authorization precedes collection; site/gateway/port/peer scope matches | Live service and browser tests |
| Wrong scope or identifier | Denial or explicit input error with zero collection | Live browser tests |
| Empty or stale records | Visible state, absent-value reason, no invented metrics | Both browser modes |
| Interval gaps | Unknown time remains unknown; no fabricated duration or uptime | Domain and history tests |
| API 4xx/5xx/429 | Explicit errors and bounded retry/admission behavior | Collection tests |
| Store or optional cache outage | No success-shaped fallback; unrelated portal remains usable | Integration and browser tests |
| Visual hierarchy | Reviewed panels, labels, chart semantics, ordering, and keyboard behavior | Destination browser evidence |
| Exportable rankings | Approved scope, units, ordering, and missing-value treatment | Audience browser tests |

Each execution record must identify assertion IDs, result, source row, destination revision, and evidence path.
An unavailable contract is a recorded blocker, not a passing substitute for full functionality.
