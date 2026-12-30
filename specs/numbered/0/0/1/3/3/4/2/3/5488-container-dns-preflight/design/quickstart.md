# Quickstart: Validate The DNS Preflight Fix

**Spec**: [../spec.md](../spec.md) | **Plan**: [../plan.md](../plan.md)

Run the checks in order. Each check names its expected result. Record each output in the issue comment.

## Rules before you start

- Start each ephemeral container through the compose group, with `.\scripts\compose.ps1`. A bare `podman run` is prohibited.
- Name each ephemeral container `misthelper-tmp-issue5488-<slug>`. Remove it when its check ends.
- Do not print the full compose configuration. It contains secret values. Filter its output as shown in Q7.
- Do not run `system prune` or `volume prune`. Those commands remove the data of other users.

## Q1. Unit, static, and subprocess tests

Command:

```powershell
python -m pytest tests/unit/config/foundation/runtime/startup/bootstrap/preflight/test_dns_preflight.py -q
```

Expected: every test passes. The summary line shows the count. Record the count.

## Q2. Shell syntax of the start script

Command:

```powershell
bash -n container/scripts/start.sh
```

Expected: no output, and exit code 0. Run this check only after the handoff from #5473 lands.

## Q3. Module behavior by hand, without a container

Commands:

```powershell
$env:DNS_FALLBACK_SERVERS = ''
python -m src.foundation.runtime.bootstrap.dns_preflight
Remove-Item Env:DNS_FALLBACK_SERVERS
```

Expected: one line that starts with `[DNS] `. On a machine that resolves `api.mist.com`, the line is the already-working line. On any other machine, the line names that no candidate resolver exists, and it points to `DNS_FALLBACK_SERVERS`.

## Q3b. An invalid MIST_HOST sends no query

Commands:

```powershell
$env:MIST_HOST = 'https://api.mist.com'
python -m src.foundation.runtime.bootstrap.dns_preflight
Remove-Item Env:MIST_HOST
```

Expected: the output is the `invalid_probe_host` line from [contracts/dns-result-line.md](contracts/dns-result-line.md). The line does not repeat the value of `MIST_HOST`.

## Q4. The image has the interpreter the start script uses

Commands:

```powershell
podman build -t misthelper:local .
.\scripts\compose.ps1 run --rm --no-deps --name misthelper-tmp-issue5488-image misthelper /bin/sh -c 'test -x /usr/local/bin/python3 && ! test -e /usr/local/bin/python3.13 && echo IMAGE_OK'
```

Expected: the line `IMAGE_OK`. If the compose provider rejects `--name`, remove the flag. Then record the name that compose generated. Remove that container in Q9.

## Q5. Reproduction of the DNS result in the image

Command:

```powershell
.\scripts\compose.ps1 run --rm --no-deps --name misthelper-tmp-issue5488-repro misthelper /bin/sh -c 'cd /app && /usr/local/bin/python3 -m src.foundation.runtime.bootstrap.dns_preflight; echo EXIT=$?'
```

Expected: one result line that matches an outcome in [contracts/dns-result-line.md](contracts/dns-result-line.md), then the line `EXIT=0`. Module warnings may appear before the result line. If the compose provider rejects `--name`, remove the flag, as Q4 describes.

## Q6. Missing interpreter gives one failure line, and the start continues

This check runs through the subprocess test in the preflight test file. Run Q1 to cover it. A manual run is not needed.

## Q7. The empty override reaches the container

Commands:

```powershell
$env:DNS_FALLBACK_SERVERS = ''
.\scripts\compose.ps1 config | Select-String 'DNS_FALLBACK_SERVERS'
Remove-Item Env:DNS_FALLBACK_SERVERS
```

Expected: the rendered line shows an empty value, for example `DNS_FALLBACK_SERVERS: ""`. Before the fix, the rendered line shows `1.1.1.1,8.8.8.8`. The filter keeps secret values out of the output.

## Q8. Worst-case time (SC-005)

Use an isolated Compose test service. Do not change the DNS settings of a shared network.
The shipped service has no host resolver file. Q5 alone does not exercise all three candidates.

1. Select the image from Q4. Disable the health check and use temporary storage for `/app/data`.
2. Set `network_mode: none`. Confirm that the container has only the loopback interface.
3. In the container only, assign `192.0.2.1` through `192.0.2.4` as loopback aliases. This step requires `NET_ADMIN` in the isolated network namespace.
4. Bind a UDP listener to port 53 on each alias. Count the requests without sending replies.
5. Set the following inputs inside the test container. Keep the system resolver timeout and retry defaults.

| Input | Test value |
| - | - |
| `MIST_HOST` | `preflight.example.test` |
| `/etc/resolv.conf` | `nameserver 192.0.2.1` |
| `DNS_FALLBACK_SERVERS` | `192.0.2.2,192.0.2.3` |
| `/etc/resolv.conf.host` | `nameserver 192.0.2.4` |

Run the Q5 module command after the listeners start. Measure from the Compose invocation through its exit.
For a second measurement, run `/start.sh` through `# DNS_PREFLIGHT_END` and put `echo CONTINUED` after that marker.
Do not start application services in the test container.

Expected: the system queries `192.0.2.1` twice. The preflight then queries each of the three candidates once, in order.
An immediate network error or an absent host entry does not test the full wait.
Both commands must exit with status 0 and leave the resolver file unchanged. Each must produce this result once:

```text
[DNS] WARNING: no resolver answered. Tried: 192.0.2.2, 192.0.2.3, 192.0.2.4.
```

Check for `CONTINUED` and compare the DNS log lines with standard error.
Record both elapsed times, including the container start. If either exceeds 30 seconds, follow [research R9](research.md).
The [verification record](https://github.com/jmorrison-juniper/MistHelper/issues/5488#issuecomment-7997681755) gives the measured times and the separate successful repair check.

## Q9. Cleanup of the ephemeral containers

Use `--rm` for each test. Filter the lists by the exact project prefix for this run.
The example uses the Q8 project name. Other tests can share the issue number.

```powershell
podman ps -a --filter "name=misthelper-tmp-issue5488-dns5501" --format "{{.Names}} {{.Status}}"
podman volume ls --filter "name=misthelper-tmp-issue5488-dns5501" --format "{{.Name}}"
podman network ls --filter "name=misthelper-tmp-issue5488-dns5501" --format "{{.Name}}"
podman pod ps --filter "name=misthelper-tmp-issue5488-dns5501" --format "{{.Name}}"
```

Expected: all four lists are empty. Check the Q4 and Q5 container names separately if they use a different prefix.
If a test resource remains, confirm ownership before you remove it by exact name.
