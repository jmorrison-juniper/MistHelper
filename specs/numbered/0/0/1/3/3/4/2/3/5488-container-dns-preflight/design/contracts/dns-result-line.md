# Contract: DNS Result Lines

**Spec**: [../../spec.md](../../spec.md) | **Data model**: [../data-model.md](../data-model.md)

This contract defines the lines that operators read in the container log. The start-script block and the module both produce these lines. A change to any text below changes an operator-visible contract, and that change needs a release note.

## Rules

1. Each start writes exactly one result line (`DnsResultLine.outcome`).
2. A result line starts with `[DNS] `. It never starts with `[DNS] Detail: `.
3. A detail line starts with `[DNS] Detail: ` (`DnsDetailLine.prefix`).
4. All text is ASCII. A line holds no newline.
5. Each line goes to stderr and to `/app/data/ssh.log`, through `log_container_event`.

## Outcomes

The placeholders in braces are filled at run time. The module chooses an outcome in this order: `invalid_probe_host`, `already_working`, `added`, `refused`, `no_answer`, `no_candidate`. The start script chooses `process_failed` when the exit status is not zero, or when the module prints no result line.

| Outcome | Source | Exact text |
| - | - | - |
| `invalid_probe_host` | module, new | `[DNS] WARNING: the value of MIST_HOST is not a bare host name, so the DNS repair did not run. Set MIST_HOST to a host name such as api.mist.com, without https:// and without a path.` |
| `already_working` | module | `[DNS] The container resolves external names. No repair is needed.` |
| `added` | module | `[DNS] Added the resolver {added}. External names resolve now.` An optional suffix follows: ` These answered nothing: {rejected}.` |
| `refused` | module | `[DNS] WARNING: the resolver {refused} answered, but the write to the container resolver file was refused. See the detail line for the cause.` An optional suffix follows: ` These answered nothing: {rejected}.` |
| `no_answer` | module | `[DNS] WARNING: no resolver answered. Tried: {rejected}.` |
| `no_candidate` | module | `[DNS] WARNING: the container cannot resolve external names, and it has no candidate resolver. Check DNS_FALLBACK_SERVERS.` |
| `process_failed` | start script | `[DNS] WARNING: the name resolution preflight did not finish. Exit status {status}. Last error line: {line}.` When the error output is empty, `{line}` reads `no error text was written`. |

## Detail lines

| Trigger | Exact text |
| - | - |
| Before the preflight runs | `[DNS] Detail: running the name resolution preflight with {python}.` |
| Each stderr line from the module | `[DNS] Detail: {message}` |

Examples of module messages that become detail lines:
- `The container cannot resolve {probe host}. Look for a working resolver.`
- `Could not write /etc/resolv.conf: [Errno 13] Permission denied`
- `Ignored the fallback resolver {entry}, because it is not an IPv4 address.`
- `The value of MIST_HOST is not a bare host name. The repair did not run.`

## Counting rule for verification

Count the lines whose text starts with `[DNS] ` and does not start with `[DNS] Detail: `. The count must equal one for every start (SC-001).
