# MistHelper SSH Remote Access Guide

## Overview
MistHelper supports remote SSH access in the application container. This lets
you connect to the running `misthelper-app` container on port 2200.

## SSH Server Features
- Custom SSH port: 2200 (avoids conflicts with host SSH)
- Dedicated user account: `misthelper`
- Password authentication for ease of use
- Sudo privileges for administrative tasks
- Persistent container mode (runs until stopped)

## Quick Start

### 1. Start the application container
```powershell
podman compose up -d --no-deps misthelper
```

This will:
- Start `misthelper-app` in detached mode.
- Publish SSH on port 2200.
- Keep ArangoDB and Redis running when they already exist.

The SSH session needs `MIST_APITOKEN` or `MIST_API_TOKEN` in the container
environment. Set one value in `.env` before you start the container.

### 2. Connect via SSH
```bash
ssh -p 2200 misthelper@localhost
```

**Default password:** `misthelper123!`

### 3. Use MistHelper
Once connected via SSH, MistHelper starts automatically:
- **Automatic Launch**: MistHelper menu appears immediately upon SSH connection
- **Session Persistence**: Each SSH connection gets its own isolated session
- **Bounded Auto-Restart**: MistHelper restarts after each operation. After five crashes in a row, the session closes and names the cause.
- **Clean Exit**: Use option "0" to properly exit and close SSH session
- **No Shell Access**: You cannot access the container's command line for security

**Note**: You never need to manually run commands - MistHelper starts automatically and manages the session for you.

## Container Management

### Check Container Status
```bash
podman ps --filter "name=misthelper-app"
```

### View Container Logs
```bash
podman logs misthelper-app
```

### Find Container IP Address
```bash
# Get container IP
podman inspect misthelper-app --format "{{.NetworkSettings.IPAddress}}"

# Get detailed network info
podman inspect misthelper-app --format "{{json .NetworkSettings}}"

# Alternative: check from inside container
podman exec misthelper-app hostname -I
```

### Stop SSH Container
```bash
podman stop misthelper-app
```

### Remove SSH Container
```bash
podman rm misthelper-app
```

## Session Restart Behavior

The script `container/scripts/misthelper-session.sh` restarts MistHelper after a
failed run. The restart stops at a limit, so a permanent fault cannot hold the
SSH session open and fill the log file.

| Control | Default | Purpose |
|---------|---------|---------|
| `MISTHELPER_MAX_START_ATTEMPTS` | 5 | Largest number of failed starts in a row before the session closes |
| `MISTHELPER_MIN_HEALTHY_SECONDS` | 30 | Smallest run time that counts as a real session and clears the crash count |
| `MISTHELPER_RESTART_DELAY_SECONDS` | 2 | First delay before a restart. The delay doubles after each failed start |
| `MISTHELPER_MAX_RESTART_DELAY_SECONDS` | 60 | Largest delay between two restarts |

With the default values, the delays run 2, 4, 8, and 16 seconds. Five failed
starts therefore take about 30 seconds. The session then closes with a failure
status and prints the last exit code, the attempt count, and the two log paths
to read.

### How to Change a Control Value

**Caution:** A `podman run -e` value will not reach the session script, and the
script will keep the default value. The SSH daemon does not pass the container
environment to a session. The same limit applies to `docker run -e` and to an
`Environment=` line in a Quadlet unit file.

Use one of these two methods instead.

1. Edit the assignment at the top of `container/scripts/misthelper-session.sh`
   and rebuild the image. Use this method for a permanent change.
2. Add the name and the value to `/etc/environment` inside the container. The
   SSH daemon reads that file at each login through PAM. Use this method for a
   test on a running container.

```bash
# Method 2: raise the attempt limit to 8 on a running container
podman exec -u root misthelper sh -c 'echo "MISTHELPER_MAX_START_ATTEMPTS=8" >> /etc/environment'
```

The new value applies to the next SSH login. An open session keeps the old
value.

## SSH Configuration Details

### Server Configuration
- **Port:** 2200
- **Authentication:** Password-based
- **Forced Command:** Automatic MistHelper session launcher
- **User:** `misthelper` by default. `MISTHELPER_SSH_USERNAME` can name a different user.
- **Session Management:** Each connection gets an isolated session with a bounded auto-restart

### Security Notes
- SSH server only accepts connections for user `misthelper`
- Root login is disabled for security
- ForceCommand prevents access to container shell
- Each user gets isolated session directory
- Automatic session cleanup on disconnect
- Password authentication is enabled for convenience
- Consider using SSH keys for production environments

## File Persistence

The SSH container maintains access to:
- `/app/data/` - Mounted from host `./data/` directory
- `/app/data/script.log` - Runtime log in the mounted `data` directory
- `/app/data/ssh.log` - SSH session log in the mounted `data` directory
- `.env` - Loaded by `compose.yml` as the container environment

All MistHelper data files and logs persist on the host system.

## Session Configuration

The container entrypoint runs `container/scripts/write-session-env.sh`.
The writer copies an explicit allowlist into `/etc/misthelper/session.env`.
The SSH session reads this file and exports the assignments before it starts MistHelper.

The allowlist contains eleven Mist and proxy names and seven database names.
The database names are `ARANGO_HOST`, `ARANGO_DATABASE`, `ARANGO_USERNAME`,
`ARANGO_ROOT_PASSWORD`, `REDIS_HOST`, `REDIS_PORT`, and `REDIS_PASSWORD`.
Set these names in the container environment through `.env`.
Existing output-format controls remain unchanged.

Warning: a wider mode can expose the API token and two database passwords to other accounts.
The session file contains these credentials.
Keep mode `0400` and the session owner.
Never print the file or any credential value.

The writer reports configuration names and a count only.
It excludes empty values and unrelated secrets.
Each container start replaces the file, so a removed setting cannot survive from an earlier start.
The writer quotes shell characters as data.

## Troubleshooting

### Connection Refused
- Verify container is running: `podman ps`
- Check port mapping: should show `0.0.0.0:2200->2200/tcp`
- View container logs: `podman logs misthelper-app`

### Authentication Failed
- Verify username: `misthelper`
- Verify password: `misthelper123!`
- Check SSH server status inside container

### Container Won't Start
- Check Podman/Docker installation
- Verify `Containerfile` syntax
- Review build logs for errors

### The SSH Session Reports No Mist API Token
The session script refuses to start MistHelper without `MIST_APITOKEN` or
`MIST_API_TOKEN`. Set one of those variables in `.env`, then recreate the
application container.

### The SSH Session Closes Right After the Connection
MistHelper failed to start five times in a row. The session prints a message
before it closes. The message names the last exit code, the attempt count, and
the two log paths. Read that message first.

```text
[SESSION] MistHelper failed 5 times in a row. The last exit code was 1.
[SESSION] The session is closed. To find the cause, read /app/data/script.log and /app/data/ssh.log.
```

The same two lines go to `/app/data/ssh.log`, so the message stays after the
terminal closes. Read `/app/data/script.log` for the MistHelper error. A missing
dependency, a bad `.env` file, and a data directory without write permission are
the common causes. To fix a permission error on a Linux host, run
`podman unshare chown -R 1000:1000 data`. On Windows and on macOS the share is
already writable, so no command is needed.

A custom SSH account gets write access through the shared group `misthelper-shared`.
The startup adds that account to the group, so the account needs no other command.
The data folder keeps the service account as its owner.

## Advanced Usage

### Custom SSH Configuration
To change SSH server settings, edit `Containerfile` and rebuild:
1. Modify the SSH configuration in `Containerfile`.
2. Rebuild: `podman build -t misthelper .`
3. Restart the application service with `podman compose up -d --no-deps misthelper`.

### Port Forwarding
`compose.yml` publishes the SSH port as `2200:2200`. To use a different host
port, add a compose override file that remaps the host side, then start the
service through the helper script:
```yaml
# compose.override.yml
services:
  misthelper:
    ports:
      - "2222:2200"
```

Caution: if you need the SSH port for a test or for a debug session, obey the
"Test and debug containers" policy in
`documentation/container-deployment.md`. Start the container inside the compose
group, name it `misthelper-tmp-<issue|pr><number>-<slug>`, publish a port in
the range 9600 through 9699, and remove the container when the test ends. Never
start a one-off container with a bare `podman run`, and never publish a
production local port. Those ports are 1161/udp, 1514/udp, 2200, 8055, 8056,
8057, 8668, 9379, 9526, and 9529.

### Network Access
For remote access from other machines, ensure:
1. Host firewall allows port 2200
2. Network routing permits SSH traffic
3. Consider security implications of remote access

**Finding Container IP for Remote Access:**
```bash
# Get container IP for direct access
podman inspect misthelper-app --format "{{.NetworkSettings.IPAddress}}"

# Connect directly to container IP (if needed)
ssh -p 2200 misthelper@<container-ip>

# Or use host IP from remote machine
ssh -p 2200 misthelper@<host-machine-ip>
```

## Integration with Development

### VS Code Remote SSH
You can connect VS Code to the SSH container:
1. Install "Remote - SSH" extension
2. Add SSH host: `misthelper@localhost:2200`
3. Connect and work directly in container environment

### Automated Workflows
Use SSH for automated MistHelper operations:
```bash
ssh -p 2200 misthelper@localhost "python MistHelper.py --menu 5 --test"
```

## Security Considerations

### Development vs Production
- **Development:** Password authentication acceptable
- **Production:** Consider SSH key authentication
- **Network:** Restrict SSH access to trusted networks

### Password Security
- Default password is for development convenience
- Change password for production use:
  ```bash
  ssh -p 2200 misthelper@localhost
  passwd
  ```

### Container Security
- Container runs as non-root user
- Sudo requires password confirmation
- SSH server configuration hardened

---

## Example Session

```bash
# Start SSH container
$ python run-misthelper.py --ssh
[BUILD] Building Podman image...
[SUCCESS] Smart Podman image built successfully!
[SSH] Starting container with SSH server...
[SUCCESS] SSH container started successfully!
[INFO] Connect with: ssh -p 2200 misthelper@localhost
[INFO] Password: misthelper123!

# Connect via SSH
$ ssh -p 2200 misthelper@localhost
misthelper@localhost's password: [misthelper123!]

# Now inside container
misthelper@container:~$ cd /app
misthelper@container:/app$ python MistHelper.py
[MistHelper menu appears...]

# Run specific operation
misthelper@container:/app$ python MistHelper.py --menu 1
[Operation executes...]

# Exit SSH session
misthelper@container:/app$ exit

# Stop container when done
$ podman stop misthelper-ssh
```

This SSH integration provides powerful remote access capabilities while maintaining all existing MistHelper functionality and security practices.