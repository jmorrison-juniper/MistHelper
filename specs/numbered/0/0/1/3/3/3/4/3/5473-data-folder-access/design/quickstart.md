# Quickstart: Validate the Data Folder Access Repair

This guide lists the checks that prove the repair. It follows `documentation/container-deployment.md` for the container procedure and `documentation/quality-gates.md` for the gates.

## 1. Focused tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/prod_readiness/operations/exporting/container/runtime/test_startup_data_folder_sharing.py tests/unit/prod_readiness/operations/exporting/container/runtime/test_startup_no_recursive_chown.py -q -p no:cacheprovider
```

The bash tests skip when no bash can open a Windows path. The POSIX mode tests skip on Windows. Run them on Linux continuous integration, or install Git for Windows, before you accept a pass.

## 2. Targeted regression slice

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/container/output_defaults tests/contract/packaging tests/unit/prod_readiness/operations/exporting/container/runtime tests/unit/prod_readiness/operations/exporting/container/build_support -q -p no:cacheprovider --timeout 600
```

The output-defaults directory pins the bytes of `Containerfile`, `Dockerfile`, and `misthelper-session.sh`. A change to one of those files fails that directory. See section 10 of `research.md`.

## 3. Local gates for the changed files

```powershell
.\.venv\Scripts\python.exe -m py_compile MistHelper.py
.\.venv\Scripts\python.exe -m ruff check tests/unit/prod_readiness/operations/exporting/container/runtime
.\.venv\Scripts\python.exe -m black --check tests/unit/prod_readiness/operations/exporting/container/runtime
bash -n container/scripts/start.sh
```

Confirm that the pinned files did not change:

```powershell
git diff --quiet -- Containerfile Dockerfile container/scripts/misthelper-session.sh compose.yml web_portal/routes/dashboard.py documentation/wiki/Data-Model.md
```

The command must exit with status 0.

## 4. Container run

Build the image from the working tree, with the build argument that the candidate build used:

```powershell
podman build --build-arg INSTALL_CORPORATE_CA=true -t localhost/misthelper:issue5473-<tag> -f Containerfile .
```

Start the image through the compose group. The constitution forbids a bare `podman run` for a test container. Use a project name, a container name, and a volume name that carry the issue number. Publish no port. Replace the live data bind mount, the live environment file, and the network with isolated values. Keep the isolation settings in a compose override file outside the repository. Keep the placeholder values in a separate environment file that holds no credential.

```powershell
.\scripts\compose.ps1 -p misthelper-tmp-issue5473-<slug> --env-file <placeholder env file> -f <override file> up -d --no-deps misthelper
```

Run the sharing probe in the same group:

```powershell
.\scripts\compose.ps1 -p misthelper-tmp-issue5473-<slug> --env-file <placeholder env file> -f <override file> run --rm --no-deps --user 0 --entrypoint sh misthelper -c "tr -d '\r' < /checks/<probe> | bash"
```

The provider in `scripts/compose.ps1` has these limits. They were found during the validation:

- The `!reset` tag removes a list key. It does not replace the key with the new list.
- The `!override` tag fails to parse.
- A short-syntax bind mount with a Windows drive letter fails with `could not parse mount`. Use the long mount syntax for such a bind.
- The provider has no `rm` subcommand. Remove a container by its exact name.

Check each result below. Read the container log through a filter that removes the account name. Use the sharing probe in the same compose group for the volume listing.

| Check | Expected result |
| - | - |
| Data-folder steps | Every `[DATA]` step reports `Done`. The final line reports that the sharing finished. |
| Container log | No line that contains `Permission denied` |
| SSH session mask | The log holds the line `[SSH] Each SSH session sets umask 0002, so its files are group writable.` |
| Metrics gateway | It starts. Without a token, it exits at the credential check, which is a configuration stage and not this defect. |
| Data root owner, group, and mode | `1000:1500` and mode `2775` |
| Files created by the services | `metrics_gateway.log` and `ssh.log` are `1000:1500` with mode `664` |
| Default account run | The data root owner is the service account, and the owner can write. No group or other mode bit changes, and no entry below the root changes |
| Cross-account append | A line appended by the SSH account to a service-created file, and by the service account to an SSH-created file, succeeds |
| Created resources | Only the isolated volume is created. No network changes. |

## 5. Cleanup

Remove the container, the volume, and the network by their exact names. Then confirm that no ephemeral container remains.

```powershell
podman rm -f misthelper-tmp-issue5473-<slug>
podman volume rm misthelper-tmp-issue5473-<slug>
podman ps -a --filter "name=misthelper-tmp-" --format "{{.Names}} {{.Status}}"
podman volume ls --filter "name=misthelper-tmp-" --format "{{.Name}}"
```

Both list commands must print nothing for this issue.
