# KULON isolated Linux pilot — review materials, not an installer

These examples prepare the existing Windows tools to use one server. They do
not change business fields, migrate data, install packages, create users, grant
sudo, enable services or open ports. Use synthetic data only. Production release
remains blocked by the acceptance items in handover 31.

## Files and fixed layout

- `requirements.proposed.txt`: seven observed candidate pins. This is **not** a
  Linux resolver result or a release lock with verified wheel hashes.
- `requirements.linux-x86_64-py312.lock.txt`: the binary wheels resolved
  and hash-checked on the actual Ubuntu 24.04 / x86_64 / CPython 3.12 pilot.
  Install with `--require-hashes --only-binary=:all:` in a dedicated venv;
  other platforms need their own verified wheel hashes. See handover 39 for
  the live deployment, wheel manifest, test evidence and remaining acceptance.
  Pillow is required by the procurement service to preview saved JPEG and PNG contracts.
- `server.example.json`: explicit isolated root and loopback port.
- `kulontool-isolated.service.example`: dedicated system service candidate.
- `nginx.example.conf`: HTTP-context include; **not** a host `nginx.conf` replacement.
- `../../tools/check_isolated_deployment.py`: read-only readiness checks.

Proposed locations (not created):

| Content | Path |
| --- | --- |
| Versioned source / venv | `/opt/kulontool-isolated/releases/<version>/source/`, `venv/` |
| Administrator-controlled version link | `/opt/kulontool-isolated/current` |
| Public server config | `/etc/kulontool-isolated/server.json` |
| Synthetic data/files/state/local | `/var/lib/kulontool-isolated/` |
| Root-owned credential helper | `/opt/kulontool-isolated/credential-helper.py` |
| Helper config / encrypted data | Fixed locations in handover 33 |
| Separate restricted proxy spool and logs | `/var/lib/kulontool-isolated-proxy/`, `/var/log/kulontool-isolated-proxy/` |

The main service account/group is proposed as `kulontool-isolated`. Data folders
must already be owned by that identity and mode 700; source/config/venv are
maintained by administrators, with the service unable to change them. The
credential helper and host key remain root-owned and are never installed from
a service-writable checkout. Helper UID, policy and host-key provisioning must
be reviewed separately. Do not use root/lvadmin/GitLab/ZenTao identities for the
main process, or reuse their data directories.

## One coordinated pilot preparation, after approval

1. Confirm Linux/Python 3.12 and the exact dedicated identity, directories,
   backend port, approved LAN endpoint and client trust plan. Confirm no port
   or directory conflict with existing services. The nginx address `192.0.2.1`
   and `kulontool.example.invalid` are documentation placeholders; replace them
   before any configuration validation or activation.
2. Resolve the seven Python dependencies on the target-compatible platform in
   an approved environment; save resolver output, wheel hashes, licenses and
   source revision. Confirm `ssl` and `fcntl`. Approve any needed python-venv,
   nginx, sudo or other OS packages before installation. Do not install the
   entire Windows requirements list.
3. Stage root-maintained source/venv and public config in the separate layout;
   provision only an empty private root owned by the service identity. Do not
   pre-create data/files/state/local inside it: the existing initializer rejects
   a nonempty root without its identity marker. Initialize the
   synthetic Admin interactively with the existing entry (below), never with a
   password in arguments/config. Do not run initialization from systemd and do
   not import a production account store or T-drive files.
4. Install/review the fixed helper **only if** synthetic Fumamx credential tests
   are included. Follow handover 33; the service does not create the host key or
   grant its own sudo policy. Lack of helper setup is not a license to use a
   plaintext fallback. With Fumamx unused, credential operations remain pending.
5. Run the preflight as the service identity. The preflight neither initializes
   data nor binds a port; actual bind/account semantic checks remain in the
   entry. Check systemd with `systemd-analyze verify` and the complete assembled
   proxy config with `nginx -t` on the real versions. These commands have **not**
   been executed by this batch.
6. Activate only the approved isolated service and proxy configuration; do not
   replace host-wide nginx configuration, restart GitLab/ZenTao or change their
   firewall/ports. Distribute a synthetic pilot HTTPS client configuration and
   public CA; never distribute the server private key.
7. Verify two Windows clients, business operations/ownership/conflicts,
   attachments, synthetic credential update/restart, load and isolated restore.
   Record pass/fail/pending against A01–A12. No production cutover is implied.

Commands shown for review, **not automatically executed**:

```text
/opt/kulontool-isolated/current/venv/bin/python -B /opt/kulontool-isolated/current/source/server_entry.py --config /etc/kulontool-isolated/server.json --initialize-admin
/opt/kulontool-isolated/current/venv/bin/python -B /opt/kulontool-isolated/current/source/tools/check_isolated_deployment.py --config /etc/kulontool-isolated/server.json
```

For local material checks, use the existing approved candidate Python with
`tools/check_isolated_deployment.py --material-only`. A pass means the local
pin/module checks pass; it is not Linux deployment or operational acceptance.
The preflight reads only marker/metadata, not account contents or other business
JSON; the running entry validates real account semantics and fails closed.

## Operating limits to verify

The service listens only on loopback. The proxy exposes only exact POST
`/v1/call`, blocks other paths, caps bodies at 24MiB, disables caching and
**disables upstream retries**. Buffered requests can contain sensitive business
content, so the proxy spool must be private and excluded from employee shares
and ordinary backup distribution. The custom access log omits URLs, user names,
headers and bodies; review real error logging and rotation without debug logging.
Nginx client timeouts measure gaps in reception, not a guaranteed total request
deadline. Do not mistake them for the backend's absolute receive deadline.

The unit deliberately leaves `NoNewPrivileges=false` for the fixed sudo helper;
it is not a complete sandbox. Verify sudo under the actual service restrictions
instead of adding contradictory protections. `KillMode=mixed` sends the initial
TERM to the main process; `SendSIGKILL=no` avoids forced termination on the stop
timeout. A stuck stop requires investigation and may leave the old process/data
lock active. Never start another writer by removing the lock file.

The 1GiB/1 CPU, task and descriptor budgets are proposals. OOM, host failure or
administrator kill can still interrupt writes. No claim is made that all saves
are transactional or every stop finishes in 90 seconds. Client/proxy timeout can
lose an acknowledgement after commit; operation-ID idempotency and multi-file
recovery remain required before production. A proxy timeout must not trigger an
automatic replay of a save.

## Offline pilot data backup and restore

`../../tools/isolated_snapshot.py` is a Linux/root maintenance command. It does
not stop/start services, schedule backups, migrate production or back up TLS keys,
the external encrypted credential vault or the shared systemd host key. A data
snapshot alone is not full disaster recovery. See handover 40 for the live drill.

Stop the pilot proxy first, then the backend and wait for both to stop. Create a
root-owned mode-700 backup parent outside the data root. The tool holds the same
persistent process lock as the service, requires the isolated marker and account
lifecycle files, refuses linked files, and publishes only a new mode-600 archive.
It verifies every recorded file's size/SHA256 before publishing. Example:

```text
python3 -B /opt/kulontool-isolated/maintenance/isolated_snapshot.py backup --root /var/lib/kulontool-isolated --destination /var/lib/kulontool-isolated-maintenance/new-snapshot.tar.gz --source-commit f592b7c79fda8a161ea7810bc3699ba7aad0d344
python3 -B /opt/kulontool-isolated/maintenance/isolated_snapshot.py restore --snapshot /var/lib/kulontool-isolated-maintenance/new-snapshot.tar.gz --destination /var/lib/kulontool-isolated-maintenance/new-restore --service-user kulontool-isolated
```

Restore validates the archive, extracts into private staging, verifies readback,
assigns the dedicated identity and atomically publishes with Linux no-replace
rename. Existing destinations and the original root are refused. Limits: 100000
files, 1 GiB per file, 16 GiB total; these are pilot bounds, not capacity acceptance.
The archive is private but **not encrypted**, and file hashes do not authenticate
an archive against a malicious administrator. Keep the hashes/evidence separately.

JSON bytes, account lifecycle and absolute attachment paths are preserved. To
test a separate restored copy, use a temporary systemd unit with private mount
namespace `BindPaths=<new-restore>:/var/lib/kulontool-isolated` and another loopback
port. This keeps the original attachment namespace inside the drill process while
the real pilot uses its own original directory. Do not rewrite old JSON paths or
start the restored copy against the original data. Stop the temporary unit after
verification; never overwrite live data or restore an old snapshot over new writes.

Any account maintenance must run as the dedicated service identity. Running auth
writes as root can replace users.json with root-owned mode-600 data and prevent
the service from starting. Root handles the service lifecycle and snapshot files,
while `runuser -u kulontool-isolated -- ...` handles application account updates.

For rollback, stop accepting requests and drain the isolated service, preserve
data/credential evidence, then switch only to a compatible source version and
re-run checks. Do not restore an old data snapshot over new writes. Do not
delete shared host keys or undo other applications' settings. Detailed real
backup/restore and production cutover still require separate acceptance.
