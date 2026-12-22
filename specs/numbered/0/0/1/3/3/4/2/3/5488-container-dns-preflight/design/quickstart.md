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

Run the reproduction from Q5 on a network that drops UDP port 53. Measure the time with `Measure-Command`.

```powershell
(Measure-Command { .\scripts\compose.ps1 run --rm --no-deps --name misthelper-tmp-issue5488-timing misthelper /bin/sh -c 'cd /app && /usr/local/bin/python3 -m src.foundation.runtime.bootstrap.dns_preflight' }).TotalSeconds
```

Expected: at most 30 seconds, which includes the container start. Record the number. If the number is above 30, follow research R9 and record the decision. If the compose provider rejects `--name`, remove the flag, as Q4 describes.

## Q9. Cleanup of the ephemeral containers

Commands:

```powershell
podman rm -f misthelper-tmp-issue5488-image misthelper-tmp-issue5488-repro misthelper-tmp-issue5488-timing
podman ps -a --filter "name=misthelper-tmp-issue5488" --format "{{.Names}} {{.Status}}"
podman volume ls --filter "name=misthelper-tmp-issue5488" --format "{{.Name}}"
podman network ls --filter "name=misthelper-tmp-issue5488" --format "{{.Name}}"
```

Expected: the three list commands print nothing. The `podman rm` command may report that a name does not exist. That message is acceptable when compose already removed the container.

Do not remove the operator's own `misthelper` service with this check.
