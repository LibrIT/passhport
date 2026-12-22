# scp without `-O`, sftp and rsync through PaSSHport — analysis

Observed in the WSL lab (Debian 13, OpenSSH 10.0p2 on both client and bastion, target
`root@localhost`), user `scplab`, branch `master` code:

| Client command | Result |
|---|---|
| `scp -O file passhport@bastion:root@localhost//tmp/f` | ✅ works (legacy protocol) |
| `scp file passhport@bastion:root@localhost//tmp/f` | ❌ `scp: Connection closed`, exit 255 |
| `ssh -s passhport@bastion sftp` | ❌ exit 1 |
| `rsync -e ssh file passhport@bastion:root@localhost//tmp/f` | ❌ `Error: This server is not in your access list` |
| `ssh passhport@bastion root@localhost false` | ⚠️ exit **0** (the target's exit code is lost) |
| `scp -O file 'passhport@bastion:root@localhost//tmp/x$(touch /tmp/pwned)'` | 🔴 `/tmp/pwned` created **on the bastion, as passhport** |

## 1. Why `-O` is needed

Since OpenSSH 9.0, `scp` uses the SFTP protocol by default: it opens the `sftp` **subsystem**
instead of running `scp -t <path>` remotely. With the forced `command=` of `authorized_keys`, sshd
runs `passhport <user>` with `SSH_ORIGINAL_COMMAND` set to the subsystem command
(`/usr/lib/openssh/sftp-server` here). `passhport/passhport::direct_connection()` only recognises
`scp …`, so this goes to `ssh_direct_command()`, which takes `/usr/lib/openssh/sftp-server` as a
target name and exits. The `target//path` written by the user is no longer in the command: it
travels inside SFTP packets (OPEN, STAT, REALPATH…), which PaSSHport never sees.

`-O` forces the legacy protocol, hence `SSH_ORIGINAL_COMMAND="scp -t target//path"`, which
`scp.parse()` understands. OpenSSH keeps `-O` for now, but legacy scp is deprecated.

## 2. Command injection in the legacy scp path (critical, pre-existing)

`connections_utils/scp.py::connect()` builds a shell string from `SSH_ORIGINAL_COMMAND`
(client-controlled) and runs it with `os.system()` **on the bastion**. Any shell metacharacter in the
path is executed as the `passhport` Unix user. That user owns the private key installed on every
target, the database and the local unauthenticated API: a PaSSHport user with access to a single
target can take over the bastion and every target. `specialconnect()` (SCP_THROUGH_TARGET) has the
same pattern.

Fix (separate branch, merged into `master` first): never use a shell. Parse the scp command
strictly (`scp` + whitelisted flags `-t|-f`, `-r -p -d -v -q`, then one path), refuse anything else,
and run `ssh` with an argument list (`subprocess`/`os.execv`), the remote path being quoted with
`shlex.quote` for the target's shell. Same for `specialconnect()`.

## 3. Options for scp (SFTP), sftp and rsync

### A. SFTP relay selected by `PASSHPORT_TARGET` (recommended)

When `SSH_ORIGINAL_COMMAND` is the sftp subsystem (`sftp-server` path or `internal-sftp`) and
`PASSHPORT_TARGET` names a target in the user's access list, PaSSHport runs
`ssh -p <port> <sshoptions> -s <login>@<target> sftp` with stdin/stdout passed through: the client
talks SFTP to the target directly, through the bastion.

```bash
scp -o SetEnv=PASSHPORT_TARGET=web01 file passhport@bastion:/var/tmp/
sftp -o SetEnv=PASSHPORT_TARGET=web01 passhport@bastion
# or once in ~/.ssh/config:  Host web01-via-bastion / SetEnv PASSHPORT_TARGET=web01
```

- Uses the existing, documented `AcceptEnv PASSHPORT_TARGET`. The variable is client-controlled but
  only **selects** a target among the authorized ones, exactly like today.
- Convenience: if the user has access to **one** target only, `PASSHPORT_TARGET` is optional.
- Works for `scp` (default protocol), `sftp`, `sshfs`, and GUI clients able to set an environment
  variable; WinSCP/FileZilla can't by default (they would need the legacy scp mode or option B).
- Logged like the other connections (logentry with a `-sftp.log` file, end of session recorded).
- Effort: small (~80 lines + tests).

### B. SFTP-aware proxy (paths `target//path` inside SFTP)

PaSSHport would implement an SFTP server (e.g. paramiko `SFTPServerInterface`) on the bastion side,
parse each path, open SFTP clients to targets and relay operations. Gives
`scp file bastion:target//path` without `-O` and multi-target GUI sessions, but it is a protocol
implementation (all SFTP operations, extensions, performance, error mapping), a new heavy dependency
and much more code to maintain and secure. Effort: large. To reconsider only if GUI clients without
environment variables are a real need.

### C. Status quo + docs

Keep `-O` documented. Cheapest, but legacy scp may disappear and the injection must be fixed anyway.

### rsync

The client runs `rsync --server [--sender] <flags> . <path>` remotely. PaSSHport can recognise
`SSH_ORIGINAL_COMMAND` starting with `rsync --server`, take the target from the last argument
(`target//path`, like scp) or from `PASSHPORT_TARGET`, check the access, and run
`ssh -p <port> <sshoptions> <login>@<target> rsync --server <flags> . <path>` with an argument list
(each argument `shlex.quote`d for the target's shell), stdin/stdout passed through.

```bash
rsync -av -e ssh dir/ passhport@bastion:web01//var/tmp/dir/
rsync -av -e "ssh -o SetEnv=PASSHPORT_TARGET=web01" dir/ passhport@bastion:/var/tmp/dir/
```

Only `--server` invocations are accepted (no arbitrary commands). Effort: small (~60 lines + tests).

### Exit codes

`ssh.connect()` (direct commands) waits for the child and drops its exit status: scripts, scp and
rsync see success on failure. The relays above (and the fix of direct commands) must exit with the
target's status.

## 4. Recommendation and order

1. Fix the injection now (`fix/scp-injection` → `master`), with unit tests of the parser.
2. Option A (SFTP relay) + rsync + exit codes on `feature/scp-sftp-rsync`; legacy `scp -O` keeps
   working unchanged.
3. Option B only if the GUI-client need is confirmed.

## 5. Test plan (WSL lab)

- Unit tests (pytest, `passhport/` side): scp parser accepts the commands generated by OpenSSH 8–10
  (`-t`, `-f`, `-r`, `-p`, `-d`, `-v`, `-q`, `//` syntax) and rejects metacharacters, extra
  arguments and unknown flags; rsync `--server` recognition; sftp subsystem detection
  (`internal-sftp`, `/usr/lib/openssh/sftp-server`, `/usr/libexec/openssh/sftp-server`).
- Lab: the six commands of the table above → legacy scp still works, the injection no longer
  creates a file, scp/sftp with `PASSHPORT_TARGET` and rsync both directions copy correctly,
  unauthorized target → refused with a message on stderr and nothing on stdout, exit codes
  propagated, log entries and log files created.
