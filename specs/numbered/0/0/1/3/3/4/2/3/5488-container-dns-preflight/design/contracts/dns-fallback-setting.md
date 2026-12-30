# Contract: DNS_FALLBACK_SERVERS

**Spec**: [../../spec.md](../../spec.md) | **Data model**: [../data-model.md](../data-model.md)

This contract defines how an operator sets the fallback resolver list, and how the module reads it.

## States

| Value in the environment | Fallback resolver list | Repair | Host resolver list |
| - | - | - | - |
| Unset | `("1.1.1.1", "8.8.8.8")`, the constant `DEFAULT_FALLBACK_SERVERS` | Runs | Used after the fallback resolver list, when the file exists |
| Blank, for example `DNS_FALLBACK_SERVERS=` | `()` | Off | Not used |
| A list, for example `10.10.1.53,10.10.1.54` | The entries in the order written | Runs | Used after the fallback resolver list, when the file exists |

Caution: a blank value turns the whole repair off. The module then uses no resolver from either list.

## Rules for each entry

1. Split the value on commas. Remove the spaces at both ends of each entry. Remove each blank entry.
2. Keep only IPv4 addresses in dot notation. Drop any other entry. A detail line names each dropped entry.
3. An address that the container already holds adds no candidate.
4. An address in a loopback range is skipped. The loopback ranges are `127.` and `0.`.
5. The order is the fallback resolver list first and the host resolver list second. No address appears twice.

## Compose

`compose.yml` sets the variable with the `-` operator:

```yaml
- DNS_FALLBACK_SERVERS=${DNS_FALLBACK_SERVERS-1.1.1.1,8.8.8.8}
```

Warning: the `:-` operator gives the default for a blank value as well. A blank value then cannot turn the repair off. Do not use `:-` for this variable.

## Host resolver list

The host resolver list is optional. It is the file `/etc/resolv.conf.host`. The shipped compose file does not mount it. An operator on Linux can mount it by hand, as an override that the documentation shows. The module does not require the mount.

## Probe host

`MIST_HOST` sets the probe host. A blank or unset value gives `api.mist.com`. A value that is not a bare host name gives the `invalid_probe_host` outcome, with no DNS query and no change to the resolver file (FR-020). The rule is in [../data-model.md](../data-model.md), entity `ProbeHost`.
