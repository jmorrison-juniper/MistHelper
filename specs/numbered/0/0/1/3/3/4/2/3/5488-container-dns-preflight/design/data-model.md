# Data Model: Container DNS Preflight Runs And Reports

**Spec**: [../spec.md](../spec.md) | **Plan**: [../plan.md](../plan.md)

Each entity below comes from the spec Key Entities section. Each constrained field has a name in the form `Entity.field`. Tasks cite these names.

## DnsRepairReport

Source: `src/foundation/runtime/bootstrap/dns_preflight.py`. The frozen dataclass that `ContainerDnsRepair.repair()` returns.

| Field | Type | Constraint |
| - | - | - |
| `DnsRepairReport.already_working` | bool | True only when the probe host resolved before any repair ran. |
| `DnsRepairReport.added` | tuple of IPv4 text | At most one address. It holds the address whose write succeeded. |
| `DnsRepairReport.rejected` | tuple of IPv4 text | The addresses that did not answer, in walk order, with no repeats. |
| `DnsRepairReport.refused` | tuple of IPv4 text | At most one address. This field is new. It holds the candidate that answered when its write was refused. The walk stops when this field holds an address. |
| `DnsRepairReport.resolved` | bool | True when `already_working` is True, or when `added` holds one address. |
| `DnsRepairReport.probe_rejected` | bool | True only when the probe host failed the bare host name rule. This field is new. When True, the repair sends no DNS query and changes no file. |

Invariants:
- `added` and `refused` are never both set.
- When `already_working` is True, `added`, `rejected`, and `refused` are empty.
- When `refused` holds an address, `resolved` is False.
- When `probe_rejected` is True, `already_working`, `added`, `rejected`, and `refused` are empty, and `resolved` is False.

## FallbackResolverList

Source: the environment variable `DNS_FALLBACK_SERVERS`. `ContainerDnsRepair.from_environment()` reads it. Compose supplies it in `compose.yml` line 135, with the operator form `${DNS_FALLBACK_SERVERS-1.1.1.1,8.8.8.8}`.

| Field | Type | Constraint |
| - | - | - |
| `FallbackResolverList.servers` | tuple of IPv4 text | Each entry is an IPv4 address after `strip()`. Blank entries are removed. An invalid entry is removed, and a detail line names it. An empty tuple turns the whole repair off, including the host resolver list. |
| `FallbackResolverList.source_default` | constant tuple | The constant `DEFAULT_FALLBACK_SERVERS` is `("1.1.1.1", "8.8.8.8")`. The module uses it only when the variable is unset. It must equal the compose default. A guard test compares them. |

## ProbeHost

Source: the environment variable `MIST_HOST`. The module stores the value as `ContainerDnsRepair._probe_host`.

| Field | Type | Constraint |
| - | - | - |
| `ProbeHost.name` | text | Non-empty after `strip()`. A blank or unset `MIST_HOST` gives `api.mist.com`. A bare host name uses ASCII letters, digits, and hyphens in dot-separated labels. Each label holds 1 to 63 characters and does not start or end with a hyphen. The whole name holds 253 characters or fewer. A value that fails these rules gives `DnsRepairReport.probe_rejected` and no DNS query. |

## ContainerResolverFile

Source: the file `/etc/resolv.conf` inside the container. The module constant is `CONTAINER_RESOLVER_FILE`.

| Field | Type | Constraint |
| - | - | - |
| `ContainerResolverFile.nameservers` | tuple of IPv4 text | Read in file order. The module appends lines that read `nameserver <IPv4>`. The module never removes or rewrites a line. |

## DnsResultLine

Source: the operator log contract in [contracts/dns-result-line.md](contracts/dns-result-line.md).

| Field | Type | Constraint |
| - | - | - |
| `DnsResultLine.outcome` | enumeration | One of `invalid_probe_host`, `already_working`, `added`, `refused`, `no_answer`, `no_candidate`, or `process_failed`. Exactly one value for each start. |
| `DnsResultLine.text` | ASCII text | One line. It starts with `[DNS] ` and does not start with `[DNS] Detail: `. |
| `DnsDetailLine.prefix` | constant text | The constant is `[DNS] Detail: `. Zero or more detail lines for each start. A detail line is never counted as a result line. |
