# Quickstart: Validate the Data Folder Access Repair

This guide lists the checks that prove the repair. It follows `documentation/container-deployment.md` § "Test and debug containers" and `documentation/quality-gates.md` for the gates.

## 1. Focused tests

Run the runtime test folder, which holds the helper tests and the updated startup guard.

```powershell
python -m pytest tests/unit/prod_readiness/operations/exporting/container/runtime -q
```

The bash tests skip when no bash can open a Windows path. Run them on Linux, or install Git for Windows, before you accept a pass.

## 2. Guard tests

```powershell
python -m pytest tests/guardrails/test_container_account_identifiers.py tests/guardrails/test_container_build_trigger.py tests/guardrails/test_container_tls_verification.py tests/contract/packaging/test_compose_rebuild_warning.py -q
```

These guards check the pinned identifiers, the build trigger paths, the environment variables of the image, and the compose image input list.

## 3. Local gates for the changed files

```powershell
python -m py_compile MistHelper.py
python -m ruff check tests/unit/prod_readiness/operations/exporting/container/runtime tests/contract/packaging/test_compose_rebuild_warning.py
python -m black --check tests/unit/prod_readiness/operations/exporting/container/runtime tests/contract/packaging/test_compose_rebuild_warning.py
```

Compare the two build files byte for byte:

```powershell
(Get-FileHash -Algorithm SHA256 Containerfile).Hash -eq (Get-FileHash -Algorithm SHA256 Dockerfile).Hash
```

The command must print `True`.

## 4. Container run through the compose group

Build the image from the working tree. Use the procedure in `documentation/container-deployment.md` § "Build the image from your working tree".

Run the service with a new volume named for this issue, and without a network. The volume and the container use the name `misthelper-tmp-issue5473-<slug>`. Publish no port. Set a custom SSH account name in the environment file of the test run. Do not print the value.

Check each result below.

| Check | Expected result |
| - | - |
| Container state after 60 seconds | Running |
| Container log | No line that contains `Permission denied` |
| Data root owner and group | Service account and shared group |
| Data root mode | 2775 |
| Files created by the service account | Group `misthelper-data` and group write |
| Write by the SSH account to `script.log` or `ssh.log` | Succeeds |
| Default account run | No owner, group, or mode change in the data root |

## 5. Cleanup

Remove the container, the volume, and the network by their exact names. Then confirm that no ephemeral container remains.

```powershell
podman rm -f misthelper-tmp-issue5473-<slug>
podman volume rm misthelper-tmp-issue5473-<slug>
podman ps -a --filter "name=misthelper-tmp-" --format "{{.Names}} {{.Status}}"
podman volume ls --filter "name=misthelper-tmp-" --format "{{.Name}}"
```

Both list commands must print nothing for this issue.
