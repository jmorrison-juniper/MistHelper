#!/bin/bash
# MistHelper Container Entrypoint
# Handles dynamic SSH user provisioning and starts the SSH daemon.
#
# SECURITY: Password never echoed. Username may be echoed (not secret).
# Environment variables honored if provided:
#   MISTHELPER_SSH_USERNAME  (defaults to misthelper)
#   MISTHELPER_SSH_PASSWORD  (defaults to build-time password if omitted)

set -e
# Fail a pipeline when any stage fails, because the last stage can hide an
# earlier failure and report success. See issue #1925.
set -o pipefail

# Write one line to stderr and to the log file.
# The container log reads stderr only. The log file lives in the data volume and
# survives the container. An operator needs both sources to find a crash cause.
log_container_event() {
    echo "$1" >&2  # Send the line to stderr, so "podman logs" reports the event.
    { echo "$1" >> /app/data/ssh.log; } 2>/dev/null || true  # Keep a copy in the log file, and never stop the container on a log write error.
}

# BEGIN data folder sharing (issue #5473)
# The service account runs the web portal, the capture portal, and the metrics
# gateway, so it must write the data folder. A custom SSH account must write it too.
# Both accounts join one shared group, and each one writes through the group bit.
# With the default account, the startup repairs only the owner of the data folder.
# The steps never widen a mode for other users, and they never walk the data folder.
#
# Warning: never add a recursive change to this block. A walk of a large data folder
# cost minutes in issue #3138, and the container stayed unhealthy during that time.
SERVICE_ACCOUNT="misthelper"  # The account that runs the services. The image always creates it.
SHARED_GROUP="misthelper-shared"  # The group that both accounts join. Its name differs from the misthelper-data volume.
SHARED_GROUP_ID=1500  # A fixed number, so each file keeps the same group after a rebuild.
SHARE_NAME_PATTERN='^[a-z_][a-z0-9_-]{0,31}$'  # The name rule of useradd and groupadd on the base image.
REDACTED_ACCOUNT_LABEL="<configured-account>"  # The text that replaces the account name in each tool message.
SHARE_FAILURES=0  # Count each failed step, so the final line names the failure.

# Run one step with a log line before and after it. A failed step is counted, and the
# configured account name never reaches the log.
share_step() {
    local description="$1"  # The text that names the step for the operator.
    shift  # Keep the rest of the arguments as the command to run.
    local output  # Hold the text that the command printed, so the account name can be removed first.
    log_container_event "[DATA] $description"  # Log the step before it runs, so a stall names the step.
    if output="$("$@" 2>&1)"; then  # Run the command, and keep its text and its status.
        log_container_event "[DATA] Done: $description"  # Log the result after the step succeeds.
    else
        log_container_event "[DATA] WARNING: could not complete: $description The startup continues."  # Name the failed step.
        if [ -n "$output" ]; then  # Show the tool text only when the tool printed some.
            log_container_event "[DATA] Tool reason: ${output//"$USERNAME"/"$REDACTED_ACCOUNT_LABEL"}"  # Replace the account name, so the log never shows it.
        fi
        SHARE_FAILURES=$((SHARE_FAILURES + 1))  # Count the failure for the final line.
    fi
}

# Return 0 when the sharing applies to a second account. A refusal is logged here, and the caller stops.
data_sharing_applies() {
    local data_root="$1"  # The data folder that both accounts write.
    if ! [[ "$USERNAME" =~ $SHARE_NAME_PATTERN ]]; then  # The account tools cannot use an unsafe name, so refuse it first.
        log_container_event "[DATA] WARNING: the configured SSH account name is not valid. Nothing changed."  # Explain the refusal without the value.
        return 1  # Tell the caller that the sharing did not run.
    fi
    if [ ! -d "$data_root" ]; then  # Every later step needs the folder to exist.
        log_container_event "[DATA] WARNING: the data folder is missing. Nothing changed."  # Name the missing folder.
        return 1  # Tell the caller that the sharing did not run.
    fi
    return 0  # The sharing applies to this account and folder.
}

# Create the shared group with its fixed number, unless this container already has it.
ensure_shared_group() {
    if getent group "$SHARED_GROUP" >/dev/null; then  # A restarted service keeps the group in the same container.
        log_container_event "[DATA] The shared group already exists."  # Log the reuse before the joins.
    else
        share_step "Creating the shared group with a fixed number." groupadd --gid "$SHARED_GROUP_ID" "$SHARED_GROUP"  # Create the group once per container.
    fi
}

# Add the configured SSH account and the service account to the shared group.
join_shared_group() {
    share_step "Joining the configured SSH account to the shared group." usermod -aG "$SHARED_GROUP" "$USERNAME"  # Keep the existing groups with -a.
    share_step "Joining the service account to the shared group." usermod -aG "$SHARED_GROUP" "$SERVICE_ACCOUNT"  # Keep the existing groups with -a.
}

# Give the service account the data folder and the shared group, with the set-group bit.
share_data_root() {
    local data_root="$1"  # The data folder that both accounts write.
    share_step "Setting the data folder owner and group." chown "$SERVICE_ACCOUNT:$SHARED_GROUP" "$data_root"  # The owner stays the service account.
    share_step "Setting group write and the set-group bit on the data folder." chmod 2775 "$data_root"  # New entries inherit the shared group.
}

# Share each regular file that sits directly in the data folder. The find call does not
# descend into subfolders, and the NUL separators keep each file name whole.
share_top_level_files() {
    local data_root="$1"  # The data folder whose top-level files both accounts write.
    local -a top_level_files=()  # Hold each top-level file name.
    mapfile -d '' top_level_files < <(find "$data_root" -maxdepth 1 -type f -print0)  # Collect the names, and leave the list empty when find fails.
    if [ "${#top_level_files[@]}" -eq 0 ]; then  # Skip the steps when the folder holds no file yet.
        log_container_event "[DATA] No top-level data file needs sharing."  # Log the empty case.
        return 0  # Leave the function, because no file needs a change.
    fi
    share_step "Sharing the top-level data files with the shared group." chgrp "$SHARED_GROUP" "${top_level_files[@]}"  # One call names every file.
    share_step "Giving the shared group write access to the top-level data files." chmod g+rw "${top_level_files[@]}"  # Add the group write bit, and keep the other bits.
}

# Give the configured account its own session folders. Each change names one folder.
share_session_folders() {
    local data_root="$1"  # The data folder that holds the per-host logs.
    local session_directory="$2"  # The folder that each SSH connection uses.
    if [ -d "$data_root/per-host-logs" ]; then  # Skip the folder when no run has created it yet.
        share_step "Giving the per-host log folder to the configured SSH account." chown "$USERNAME" "$data_root/per-host-logs"  # Change the owner of this folder only.
    fi
    if [ -d "$session_directory" ]; then  # Skip the folder when it does not exist.
        share_step "Giving the session folder to the configured SSH account." chown "$USERNAME" "$session_directory"  # Change the owner of this folder only.
    fi
}

# Give the service account the data folder when it is also the configured account. One
# account needs no shared group, so only the owner and the owner bits change.
repair_service_data_root() {
    local data_root="$1"  # The data folder that the service account writes.
    if [ ! -d "$data_root" ]; then  # Every step needs the folder to exist.
        log_container_event "[DATA] WARNING: the data folder is missing. Nothing changed."  # Name the missing folder.
        return 0  # Keep the startup going, because the warning is already logged.
    fi
    log_container_event "[DATA] The configured SSH account is the service account. Only the data folder owner and owner bits change."  # Explain the scope without the name.
    share_step "Setting the data folder owner to the service account." chown "$SERVICE_ACCOUNT" "$data_root"  # Change the owner of this folder only.
    share_step "Giving the owner read, write, and search access to the data folder." chmod u+rwx "$data_root"  # Add the owner bits, and keep the other bits.
}

# Share the data folder through the shared group, and report the outcome once.
share_data_folder() {
    local data_root="$1"  # The data folder that both accounts write.
    local session_directory="$2"  # The folder that each SSH connection uses.
    if [ "$USERNAME" = "$SERVICE_ACCOUNT" ]; then  # One account owns the folder, so only the owner needs a repair.
        repair_service_data_root "$data_root"  # Give the service account the folder, and change no entry below it.
        return 0  # Keep the startup going, because each step logs its own outcome.
    fi
    if ! data_sharing_applies "$data_root"; then  # Stop when the sharing does not apply.
        return 0  # Keep the startup going, because the refusal is already logged.
    fi
    SHARE_FAILURES=0  # Start the count for this startup.
    log_container_event "[DATA] Sharing the data folder with the service account and the configured SSH account."  # Log the start before the first change.
    ensure_shared_group  # Create the group, so both joins find it.
    join_shared_group  # Let both accounts write through the group.
    share_data_root "$data_root"  # Give the folder the group and the set-group bit.
    share_top_level_files "$data_root"  # Share the files that already exist.
    share_session_folders "$data_root" "$session_directory"  # Give the configured account its own folders.
    if [ "$SHARE_FAILURES" -eq 0 ]; then  # Report success only when every step passed.
        log_container_event "[DATA] The data folder sharing finished."  # Name the result for the operator.
    else
        log_container_event "[DATA] WARNING: $SHARE_FAILURES data folder step(s) failed. The startup continues, and a service may fail to write a file."  # Name the consequence for the operator.
    fi
}

# Set the group-write mask for each SSH session. The login stack resets the mask, so the
# forced session command sets it again. The wrapper is added once per container.
apply_session_umask() {
    local config_file="$1"  # The sshd drop-in that holds the forced session command.
    if ! grep -q "^ForceCommand " "$config_file"; then  # Refuse to guess a command that the image did not write.
        log_container_event "[SSH] WARNING: the forced session command is missing. Session files may not be group writable."  # Name the consequence for the operator.
        return 0  # Keep the startup going, because the session still starts.
    fi
    if grep -q "^ForceCommand umask 0002 " "$config_file"; then  # A restarted container already holds the wrapper.
        return 0  # Leave the existing wrapper in place.
    fi
    sed -i 's|^ForceCommand \(.*\)$|ForceCommand umask 0002 \&\& exec \1|' "$config_file"  # Keep the existing command after the mask.
    log_container_event "[SSH] Each SSH session sets umask 0002, so its files are group writable."  # Log the change for the operator.
}
# END data folder sharing

USERNAME="${MISTHELPER_SSH_USERNAME:-misthelper}"
PASSWORD="${MISTHELPER_SSH_PASSWORD:-}"

# Ensure ssh.log exists and is writable by misthelper user
touch /app/data/ssh.log
chown misthelper:misthelper /app/data/ssh.log
chmod 664 /app/data/ssh.log

# Corporate TLS trust store.
# The image verifies every TLS certificate. An operator behind a
# TLS-inspecting proxy mounts the proxy root certificate into
# /usr/local/share/ca-certificates. This step adds the mounted certificate to
# the system trust store, so the check stays on. See issue #1906.
CUSTOM_CA_DIR="/usr/local/share/ca-certificates"
if ls -A "$CUSTOM_CA_DIR"/*.crt >/dev/null 2>&1; then
    echo "[TLS] Installing operator-supplied root certificates from $CUSTOM_CA_DIR" >> /app/data/ssh.log
    # Check each file before the install.
    # Warning: update-ca-certificates exits 0 and appends the raw bytes even when
    # the file is not a certificate, so neither the exit status nor the bundle
    # content can report a bad file. Parse each file instead.
    CA_INSTALL_FAILURES=0
    for CA_FILE in "$CUSTOM_CA_DIR"/*.crt; do
        CA_NAME=$(basename "$CA_FILE")  # Name the file in every message, so the operator knows which one failed.
        # Test for the PEM header first. update-ca-certificates reads PEM only,
        # and it reports "1 added" for a DER file that it cannot use. OpenSSL 3
        # auto-detects the encoding, so a parse test alone accepts a DER file.
        if grep -q -- "-----BEGIN CERTIFICATE-----" "$CA_FILE" && openssl x509 -in "$CA_FILE" -noout >/dev/null 2>&1; then
            echo "[TLS] Read $CA_NAME as a PEM certificate." >> /app/data/ssh.log
        elif openssl x509 -in "$CA_FILE" -noout >/dev/null 2>&1; then
            # The file holds a real certificate in an encoding the trust store cannot read.
            CA_INSTALL_FAILURES=$((CA_INSTALL_FAILURES + 1))
            echo "[TLS] WARNING: $CA_NAME is not PEM. The trust store cannot use it." >> /app/data/ssh.log
            echo "[TLS] WARNING: Convert it with: openssl x509 -inform DER -in $CA_NAME -out $CA_NAME.pem" >> /app/data/ssh.log
        else
            # Count the failure, because the summary line below must not claim success.
            CA_INSTALL_FAILURES=$((CA_INSTALL_FAILURES + 1))
            echo "[TLS] WARNING: $CA_NAME is not a certificate that the trust store can read." >> /app/data/ssh.log
            echo "[TLS] WARNING: Check that $CA_NAME holds one PEM certificate." >> /app/data/ssh.log
        fi
    done
    # Keep the container alive if the command fails. The count above decides the result.
    update-ca-certificates >> /app/data/ssh.log 2>&1 || true
    if [ "$CA_INSTALL_FAILURES" -eq 0 ]; then
        # Print the success line only when every file parsed as a certificate.
        echo "[TLS] Trust store updated. Certificate verification stays on." >> /app/data/ssh.log
    else
        echo "[TLS] WARNING: $CA_INSTALL_FAILURES certificate file(s) failed to install." >> /app/data/ssh.log
        echo "[TLS] WARNING: A connection through the proxy will fail until you repair them." >> /app/data/ssh.log
    fi
else
    echo "[TLS] No operator-supplied root certificate found. The default trust store applies." >> /app/data/ssh.log
fi

# Report a run-time bypass of certificate verification.
# A bypass is never the default. An operator must pass the variable at run
# time. The container records a warning, so the operator sees the exposure.
if [ "${PYTHONHTTPSVERIFY:-1}" = "0" ]; then
    echo "[TLS] WARNING: PYTHONHTTPSVERIFY=0 turns off certificate verification." >> /app/data/ssh.log
    echo "[TLS] WARNING: An attacker on the network path can read the Mist API token." >> /app/data/ssh.log
fi
for CA_VARIABLE in REQUESTS_CA_BUNDLE CURL_CA_BUNDLE SSL_CERT_FILE; do
    # An empty value removes the trust store. An unset value keeps the default.
    CA_VALUE="${!CA_VARIABLE-unset}"
    if [ -z "$CA_VALUE" ]; then
        echo "[TLS] WARNING: $CA_VARIABLE is empty, which removes the trust store." >> /app/data/ssh.log
        echo "[TLS] WARNING: Point $CA_VARIABLE at a mounted root certificate." >> /app/data/ssh.log
    fi
done

# Repair container name resolution before any service starts.
#
# Why: the container must resolve api.mist.com. Under Podman the container gets
# one nameserver, the Podman DNS proxy on the bridge gateway. That proxy answers
# a container name, and it forwards every other name to an upstream resolver.
# When the network holds no upstream resolver, the proxy forwards nothing, and
# every Mist API call fails with "Temporary failure in name resolution".
#
# The manual repair is "podman network update <network> --dns-add <address>".
# That command is manual, and "compose down" discards the network, so the repair
# does not survive a restart. This step removes the manual work. It reads the
# resolver list of the host, which compose mounts at /etc/resolv.conf.host, and
# it adds the first address that answers.
#
# The step runs before every service, because a service that starts without name
# resolution reports a wrong fault to the operator.
#
# Warning: keep the "|| true" guard. A container that cannot resolve a name must
# still start, because the portal then names the fault. A container that never
# starts gives the operator no message at all.
DNS_PREFLIGHT_REPORT="$(cd /app && /usr/local/bin/python3.13 -m src.foundation.runtime.bootstrap.dns_preflight 2>/dev/null)" || true
if [ -n "$DNS_PREFLIGHT_REPORT" ]; then
    log_container_event "$DNS_PREFLIGHT_REPORT"  # One line, so the container log stays readable.
else
    log_container_event "[DNS] WARNING: the name resolution preflight did not run."
fi

# If a different username is requested, create it (idempotent).
if ! id "$USERNAME" >/dev/null 2>&1; then
    echo "[SSH] Creating user $USERNAME" >> /app/data/ssh.log
    useradd -m -s /bin/bash "$USERNAME" || true
    usermod -aG sudo "$USERNAME" || true
fi

# Share the data folder with the configured SSH account, after the account exists.
# Giving the folder to the configured account alone stopped the metrics gateway,
# because the services run as the service account (issue #5473).
share_data_folder /app/data /app/sessions  # Give both accounts write access through the shared group.

# Update password if provided (non-empty).
if [ -n "$PASSWORD" ]; then
    echo "$USERNAME:$PASSWORD" | chpasswd
    echo "[SSH] Applied runtime password for $USERNAME" >> /app/data/ssh.log
else
    echo "[SSH] No runtime password override provided; using build-time password." >> /app/data/ssh.log
fi

# Adjust AllowUsers directive to reflect chosen username.
if [ -f /etc/ssh/sshd_config.d/misthelper.conf ]; then
    if grep -q "^AllowUsers " /etc/ssh/sshd_config.d/misthelper.conf; then
        sed -i "s/^AllowUsers .*/AllowUsers $USERNAME/" /etc/ssh/sshd_config.d/misthelper.conf
    else
        echo "AllowUsers $USERNAME" >> /etc/ssh/sshd_config.d/misthelper.conf
    fi
    apply_session_umask /etc/ssh/sshd_config.d/misthelper.conf  # Set the group-write mask for each SSH session (issue #5473).
fi

echo "[SSH] Starting MistHelper SSH Service on port 2200..." >> /app/data/ssh.log
echo "[SSH] Each SSH connection spawns its own MistHelper session." >> /app/data/ssh.log
echo "[SSH] Connect with: ssh -p 2200 $USERNAME@<container-ip>" >> /app/data/ssh.log
echo "[SSH] Use option 0 in MistHelper to disconnect." >> /app/data/ssh.log

# Carry the runtime configuration into every SSH session.
#
# Why: `compose.yml` supplies the credentials through `env_file`, which fills
# the environment of this process and writes no file. The SSH daemon starts each
# session with a fresh environment, and `PermitUserEnvironment` stays off. A
# session therefore reached MistHelper with no API token, the preflight refused,
# and the restart loop repeated the same permanent fault five times. Issue #2181
# holds that report.
#
# This step runs as root, so it is the one writer. `misthelper-session.sh` is
# the one reader. The helper script owns the allowlist and the file mode, so a
# test proves those rules without a container start.
SESSION_ENV_FILE="${MISTHELPER_SESSION_ENV_FILE:-/etc/misthelper/session.env}"
SESSION_ENV_WRITER="${MISTHELPER_SESSION_ENV_WRITER:-/usr/local/bin/write-session-env.sh}"

if [ -x "$SESSION_ENV_WRITER" ]; then
    if SESSION_ENV_REPORT="$("$SESSION_ENV_WRITER" "$USERNAME" "$SESSION_ENV_FILE")"; then
        log_container_event "$SESSION_ENV_REPORT"  # The helper names the variables and prints no value.
    else
        log_container_event "[SSH] WARNING: could not write $SESSION_ENV_FILE. An SSH session will find no API token."
    fi
else
    log_container_event "[SSH] WARNING: $SESSION_ENV_WRITER is missing. An SSH session will find no API token."
fi

# Determine web portal port (default 8055)
WEB_PORT="${WEB_PORT:-8055}"

# Read the grace period, so bash and the Python shutdown path share one value.
SHUTDOWN_GRACE_SECONDS="${PORTAL_OPERATION_SHUTDOWN_GRACE_SECONDS:-30}"
# Add a margin past the grace period, so bash waits longer than Gunicorn before it forces a kill.
CONTAINER_KILL_MARGIN_SECONDS=10

# Size the thread pool. One open event stream holds one thread for its whole
# life, so the pool must hold more threads than the operator opens browser
# tabs. A thread that waits on a stream uses almost no processor time, so a
# larger pool costs little memory. Issue #3164 recorded the outage that four
# threads caused.
PORTAL_THREADS="${PORTAL_THREADS:-24}"
log_container_event "[PORTAL] Using $PORTAL_THREADS worker threads."  # Name the count, so a later outage has the value in the log.
# Warning: each su -c string parses this value again, so keep the single quotes in its launch lines.
ACCESS_LOG_FORMAT='%(h)s %(l)s %(u)s %(t)s "%(r)s" status=%(s)s bytes=%(b)s response_time_us=%(D)s refusal_code=%({X-MistHelper-Refusal-Code}o)s'  # Keep timing and refusal data in safe fixed fields.

# Create group-writable files, so the configured SSH account can write what a service creates (issue #5473).
umask 0002  # Give the group write permission to each new file and folder that a service creates.

# Start Gunicorn web portal in the background
# Warning: do not add a dash to `su`. A dash starts a login shell, which clears
# the environment. Every runtime variable that `compose.yml` supplies is then
# lost, and the portal starts with no database address and no allow list.
log_container_event "[PORTAL] Starting the web portal on port $WEB_PORT."  # Report the start before the launch, so a failed launch has a start point in the log.
# Keep this master on its own socket, so a reload cannot take the capture portal's control path.
su misthelper -c "cd /app && gunicorn wsgi:app \
    --bind 0.0.0.0:${WEB_PORT} \
    --control-socket /home/misthelper/.gunicorn/portal.ctl \
    --workers 1 \
    --worker-class gthread \
    --threads ${PORTAL_THREADS} \
    --timeout 120 \
    --graceful-timeout ${SHUTDOWN_GRACE_SECONDS} \
    --access-logfile /app/data/portal_access.log \
    --access-logformat '$ACCESS_LOG_FORMAT' \
    --error-logfile /app/data/portal_error.log" &
GUNICORN_PID=$!
SSHD_PID=""  # Clear the sshd PID, because a signal can start the cleanup before the daemon starts.
SNMPD_PID=""  # Clear the snmpd PID, because a signal can start the cleanup before the daemon starts.
METRICS_PID=""  # Clear the metrics PID, because a signal can start cleanup before the gateway starts.
log_container_event "[PORTAL] Started the web portal with PID $GUNICORN_PID."  # Name the PID, so the operator can match a later crash line to this service.

# Wait for one PID to exit on its own, then force it, so cleanup never hangs forever.
_wait_for_pid_or_kill() {
    local pid="$1"  # Process to wait for before a forced kill.
    local grace_seconds="$2"  # Seconds to wait before SIGKILL.
    local waited=0  # Counts the seconds already spent waiting.
    while kill -0 "$pid" 2>/dev/null; do
        if [ "$waited" -ge "$grace_seconds" ]; then
            # Log the forced kill, so an operator can see the grace period ran out.
            log_container_event "[CONTAINER] PID $pid did not exit in ${grace_seconds}s, sending SIGKILL"
            kill -9 "$pid" 2>/dev/null || true
            break
        fi
        sleep 1  # Poll once a second, so the check stays cheap and still responsive.
        waited=$((waited + 1))
    done
    wait "$pid" 2>/dev/null || true
}

# Determine upgrade capture portal port (default 8056)
CAPTURE_PORT="${CAPTURE_PORT:-8056}"

# Determine the metrics gateway port (default 8057).
METRICS_PORT="${METRICS_PORT:-8057}"
if ! [[ "$METRICS_PORT" =~ ^[0-9]+$ ]] || [ "$METRICS_PORT" -lt 1024 ] || [ "$METRICS_PORT" -gt 65535 ]; then
    log_container_event "[METRICS] ERROR: METRICS_PORT must be between 1024 and 65535."
    exit 1
fi

# Determine the unprivileged SNMP service port and community.
SNMP_PORT="${SNMP_PORT:-1161}"
SNMP_COMMUNITY="${SNMP_COMMUNITY:-misthelper}"
METRICS_SNMP_BASE_OID="${METRICS_SNMP_BASE_OID:-.1.3.6.1.4.1.8072.9999.9999}"
SNMP_CONFIG="/etc/snmp/snmpd.conf"
if ! [[ "$SNMP_PORT" =~ ^[0-9]+$ ]] || [ "$SNMP_PORT" -lt 1024 ] || [ "$SNMP_PORT" -gt 65535 ]; then
    log_container_event "[SNMP] ERROR: SNMP_PORT must be between 1024 and 65535."
    exit 1
fi
if ! [[ "$SNMP_COMMUNITY" =~ ^[A-Za-z0-9_.-]+$ ]]; then
    log_container_event "[SNMP] ERROR: SNMP_COMMUNITY contains unsupported characters."
    exit 1
fi
mkdir -p /etc/snmp  # Create the SNMP config directory if it does not exist
printf '%s\n' \
    "agentAddress udp:${SNMP_PORT}" \
    "rocommunity ${SNMP_COMMUNITY} 0.0.0.0/0" \
    "pass_persist ${METRICS_SNMP_BASE_OID} /usr/local/bin/python3 /app/MistHelper.py --metrics-snmp" \
    > "$SNMP_CONFIG"

# Stop Net-SNMP from loading a MIB file at startup.
#
# Why: Debian ships no IETF or IANA MIB file, because the license does not
# permit redistribution. Net-SNMP still tries to load every module, so it prints
# about 520 parse errors such as "Cannot find module (SNMPv2-SMI)" and
# "Undefined identifier: enterprises". The errors flood the container log on
# every start, and they hide a real fault.
#
# The agent needs no MIB file. A MIB translates a number into a name, and that
# translation belongs to the monitoring system. Observium loads
# documentation/mibs/MISTHELPER-MIB.mib for that purpose.
#
# This file serves the command line tools that an operator runs inside the
# container, such as snmpget and snmpwalk. The token is the value Debian ships
# in its own snmp.conf for the same reason.
printf '%s\n' \
    "# The agent serves numeric OIDs only, so it loads no MIB file." \
    "mibs :" \
    > /etc/snmp/snmp.conf

# Warning: the file above does not reach snmpd. The daemon starts with -C, which
# tells Net-SNMP to read the one named file and to skip every default file,
# including snmp.conf. An empty MIBS value is the only setting that reaches the
# daemon, so export it here. Removing this line returns about 520 error lines to
# the container log.
export MIBS=

# Start the capture portal in a second Gunicorn process.
# A separate process keeps a long upgrade run away from the data browsing
# portal, so a fault in one portal cannot stop the other.
# Warning: `su` carries no dash here for the reason given above. With a dash,
# CAPTURE_ALLOWED_IPS never reaches the portal and every client address passes.
log_container_event "[CAPTURE] Starting the upgrade capture portal on port $CAPTURE_PORT."  # Report the start before the launch, so a failed launch has a start point in the log.
# Keep this master on its own socket, so a reload cannot take the web portal's control path.
su misthelper -c "cd /app && gunicorn wsgi_capture:app \
    --bind 0.0.0.0:${CAPTURE_PORT} \
    --control-socket /home/misthelper/.gunicorn/capture.ctl \
    --workers 1 \
    --worker-class gthread \
    --threads 4 \
    --timeout 120 \
    --access-logfile /app/data/capture_access.log \
    --access-logformat '$ACCESS_LOG_FORMAT' \
    --error-logfile /app/data/capture_error.log" &
CAPTURE_PID=$!
log_container_event "[CAPTURE] Started the upgrade capture portal with PID $CAPTURE_PID."  # Name the PID, so the operator can match a later crash line to this service.

# Start the metrics gateway as the unprivileged application account.
log_container_event "[METRICS] Starting the metrics gateway on port $METRICS_PORT."
su misthelper -c "cd /app && exec /usr/local/bin/python3 /app/MistHelper.py --metrics-gateway >> /app/data/metrics_gateway.log 2>&1" &
METRICS_PID=$!
log_container_event "[METRICS] Started the metrics gateway with PID $METRICS_PID."  # Name the PID for service supervision.

# Trap signals to stop every process
cleanup() {
    local final_status="${1:-0}"  # Default to 0, because an operator stop is a success and needs no restart.
    log_container_event "[CONTAINER] Shutting down. The exit status will be $final_status."  # Report the plan before the shutdown, so the operator sees the cause order.
    # Match the bash-side deadline to Gunicorn's own --graceful-timeout, plus a margin.
    local kill_wait
    kill_wait=$((SHUTDOWN_GRACE_SECONDS + CONTAINER_KILL_MARGIN_SECONDS))
    kill "$GUNICORN_PID" 2>/dev/null || true
    kill "$CAPTURE_PID" 2>/dev/null || true
    kill "$METRICS_PID" 2>/dev/null || true
    kill "$SSHD_PID" 2>/dev/null || true
    kill "$SNMPD_PID" 2>/dev/null || true
    # Wait for a clean exit within the bound, so an in-flight operation can finish first.
    _wait_for_pid_or_kill "$GUNICORN_PID" "$kill_wait"
    _wait_for_pid_or_kill "$CAPTURE_PID" "$kill_wait"
    _wait_for_pid_or_kill "$METRICS_PID" "$kill_wait"
    _wait_for_pid_or_kill "$SSHD_PID" "$kill_wait"
    _wait_for_pid_or_kill "$SNMPD_PID" "$kill_wait"
    log_container_event "[CONTAINER] Shutdown complete. The container exits with status $final_status."  # Report the result after the shutdown, so the operator can match the status to the cause.
    exit "$final_status"  # Report the real status, because a fixed 0 hides a crash from every restart policy.
}
# An operator stop is a success, so report 0 and let the orchestrator leave the container down.
trap 'cleanup 0' SIGTERM SIGINT

# Start SSH daemon in the background
/usr/sbin/sshd -D &
SSHD_PID=$!
log_container_event "[CONTAINER] Started sshd with PID $SSHD_PID."  # Name the PID, so the operator can match a later crash line to this service.

# Start Net-SNMP on the unprivileged published port.
log_container_event "[SNMP] Starting snmpd on UDP port $SNMP_PORT."
/usr/sbin/snmpd -f -Lo -C -c "$SNMP_CONFIG" &
SNMPD_PID=$!
log_container_event "[SNMP] Started snmpd with PID $SNMPD_PID."  # Name the PID for service supervision.

# Wait for the first service to exit, then report the exit as a fault.
# Warning: "wait -n" returns the status of the service that ended. A discarded
# status makes a crash look like a clean stop, and no restart policy fires.
# See issue #1925.
log_container_event "[CONTAINER] Supervising the web portal (PID $GUNICORN_PID), the capture portal (PID $CAPTURE_PID), the metrics gateway (PID $METRICS_PID), sshd (PID $SSHD_PID), and snmpd (PID $SNMPD_PID)."  # Record each supervised service, so a later crash line has a start point.
set +e  # Turn off the exit-on-error option, so a crash reaches the report below instead of ending the script in silence.
wait -n "$GUNICORN_PID" "$CAPTURE_PID" "$METRICS_PID" "$SSHD_PID" "$SNMPD_PID" 2>/dev/null
SERVICE_EXIT_STATUS=$?  # Keep the status of the service that ended, because the container must report that status.
set -e  # Restore the exit-on-error option for the rest of the script.

# Name the service that ended.
# The shell reaps the process that "wait -n" returned, so that process no longer
# answers a signal test. The other process still answers.
CRASHED_SERVICE="an unknown service"  # Hold a safe default, because a race can end both services together.
if ! kill -0 "$GUNICORN_PID" 2>/dev/null; then
    CRASHED_SERVICE="the gunicorn web portal"  # The portal no longer answers, so the portal ended first.
elif ! kill -0 "$CAPTURE_PID" 2>/dev/null; then
    CRASHED_SERVICE="the upgrade capture portal"  # The capture portal no longer answers, so it ended first.
elif ! kill -0 "$METRICS_PID" 2>/dev/null; then
    CRASHED_SERVICE="the metrics gateway"  # The gateway no longer answers, so the gateway ended first.
elif ! kill -0 "$SSHD_PID" 2>/dev/null; then
    CRASHED_SERVICE="the sshd daemon"  # The daemon no longer answers, so the daemon ended first.
elif ! kill -0 "$SNMPD_PID" 2>/dev/null; then
    CRASHED_SERVICE="the snmpd daemon"  # The daemon no longer answers, so the daemon ended first.
fi

# Turn a status of 0 into a failure status.
# A supervised service must run for the life of the container. An exit is a
# fault even when the service itself reports success.
if [ "$SERVICE_EXIT_STATUS" -eq 0 ]; then
    SERVICE_EXIT_STATUS=1  # Report a failure, because a status of 0 tells the restart policy that the work is complete.
fi

log_container_event "[CONTAINER] ERROR: $CRASHED_SERVICE exited with status $SERVICE_EXIT_STATUS."  # Name the service and the status, because the operator needs both to find the cause.
log_container_event "[CONTAINER] ERROR: The container stops the other services and exits with a failure status."  # State the next step, so the operator knows that a restart policy can act.
cleanup "$SERVICE_EXIT_STATUS"  # Stop the other services, then exit with the captured status.
