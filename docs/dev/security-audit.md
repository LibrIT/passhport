# Security audit (December 2026)

Scope: passhportd (API), the `passhport` script, passhweb, passhport-admin, `tools/bin`.
Branch `fix/security-audit` (from `master`). Each finding gives the risk, an attack scenario,
the fix and its test. Installation scripts are not modified (see "Not fixed").

Severity: **Critical** = takeover of the bastion or of the targets by a low privileged user or an
anonymous visitor; **High** = same with conditions, or secrets disclosure; **Medium/Low** =
hardening.

The command injection through scp paths (`os.system` on the bastion) was fixed earlier, see
`docs/dev/scp-sftp-rsync.md` (already in `master`).

| # | Component | Finding | Severity |
|---|---|---|---|
| S1 | passhweb | Session signing key written in the sources | Critical |
| S2 | passhweb | Creation/edition forms without authorization check | Critical |
| S3 | passhweb | `/config` lets any user replace the bastion's private key | Critical |
| S4 | passhportd + passhweb | Command injection in file downloads | Critical |
| S5 | passhweb, passhportd, passhport-admin | `eval()` on API answers / script output | High |
| S6 | passhweb | Stored XSS in the tables | High |
| S7 | passhweb | Every visitor is superadmin when LDAP is disabled (default) | High |
| S8 | passhportd | Any process of the passhport user can be killed | Medium |
| S9 | passhportd | Target root passwords on a command line, shell, weak random | High |
| S10 | passhportd | Shell built from target fields (access check) | Medium |
| S11 | passhportd | LDAP passwords sent in clear before STARTTLS | High |
| S12 | passhport, passhportd | Session logs and files readable by every local user | High |
| S13 | passhport | Predictable file in /tmp | Low |
| S14 | passhportd | Public default SALT (key of the stored root passwords) | High |
| S15 | passhweb | TLS certificate of passhportd not checked | Low |
| S16 | passhweb | Session cookies without SameSite/Secure (CSRF) | Medium |
| S17 | passhportd | ssh port forwarding allowed to every user (tunnel to the local API) | Critical |

## S1 — passhweb session key in the sources (Critical)

`tools/bin/passhweb.wsgi` set `SECRET_KEY = "bsqdttyqiuceccmcmpgg"`, the same value as
`passhweb.ini`. Flask sessions are only signed with this key: anybody can forge a cookie
`{"_user_id": "<superadmin>"}` (e.g. with `flask-unsign`) and is logged in as that user on every
installation, without password. From there: create users with their own key, give themselves
access to every target (and S2/S3 give command execution).

Fix: the WSGI entry uses `config.SECRET`. An empty or public value is replaced by a random key
(64 hex chars) stored in `SECRET_FILE` (`/home/passhport/var/passhweb.secret`, mode 0600) and
reused at restart. Existing sessions are invalidated once (users log in again).
Tests: `passhweb/tests/test_security.py::test_secret_*`, `test_wsgi_has_no_hardcoded_secret`.

## S2 — passhweb forms without authorization (Critical)

`/edit/<element>[/<name>]` only checked rights for the GET. A POST from any logged in user
(e.g. an LDAP user with access to one target) created or modified users, targets and groups:
give oneself access to every target, change a target's SSH options to
`-oProxyCommand=<command>` (executed on the bastion as `passhport` at the next connection), etc.

Fix: POST allowed to superadmins; a manager may edit their own usergroup; a user may edit their
own user (key, comment) but neither rename it nor change the log size limit. Unknown element
names are refused. Refusals are logged.
Tests: `test_edit_*`, `test_user_edits_own_key_only`, `test_manager_edits_own_usergroup`.

## S3 — passhweb `/config` (Critical)

The POST of `/config` wrote the bastion's SSH private/public key and the SSL key/certificate for
any logged in user, and logged the whole form (private keys) in the Apache log.

Fix: same rule as the GET (first configuration, LDAP disabled) and superadmin only; the form is
no longer logged, only who wrote the files. The page never worked for a first installation and has
been removed since.

## S4 — command injection in file downloads (Critical)

`/prepdownload` and `/download` (passhportd, called by passhweb for users with access to a
target) built `ssh ... ls <filename> | wc -l` and `scp ...:<filename>`:
- the file name was interpreted by the target's shell: `/tmp/x;<command>` ran a command on the
  target with the target login (often root), bypassing session recording;
- the `player` field was never checked: `-oProxyCommand=<command>` executed a command **on the
  bastion** as `passhport`; a target name like `..@x` changed the key path.

Fix: passhportd checks the player (`host` or `user@host`, no option) and the key name, refuses
newlines, puts `--` before the host and quotes the file name (`shlex.quote`) for the target's
shell; the file is streamed with `ssh ... cat -- <file>` (no scp, whose path handling differs
between protocols). passhweb only accepts a player of the user's own list. The
`Content-Disposition` file name is sanitised. (The players have been removed since.)
Tests: `passhportd/app/tests/test_security.py::test_download_*`,
`passhweb/tests/test_security.py::test_download_refuses_foreign_target`.

## S5 — `eval()` on data (High)

passhweb evaluated API answers with `eval()` (`check_list`, players, name lists); passhportd
evaluated the output of the external open-access script; passhport-admin the target passwords
answer. These answers contain user data (comments, names): a comment such as
`"+__import__('os').system('...')+"` would be executed in passhweb (as `passhport`).

Fix: `json.loads` / `ast.literal_eval` (data only, never code). Test: `test_safe_list_never_evaluates`.

## S6 — stored XSS in passhweb (High)

The tables (users, targets, groups, connections, passwords...) are HTML built by concatenation
with raw values. A comment or name `<img src=x onerror=...>` ran JavaScript in the browser of every
superadmin who listed it (actions in their name, session theft).

Fix: every value read from passhportd for these tables is HTML escaped (and backslashes/control
characters neutralised, so it can't break the generated JSON); forms keep raw values (Jinja
escapes them); member links escape the names.
Tests: `test_check_list_escapes_html`, `test_datatable_comment_escaped`, `test_member_links_escaped`.

## S7 — anonymous superadmin when LDAP is disabled (High, behaviour change)

With `[Modules] LDAP = False` (the default of `passhweb.ini`), `/login` logged every visitor as
`passhadmin` and every user was superadmin; passhweb listens on `0.0.0.0:443`.

Fix: refused by default with an explicit message. Either enable the authentication
(`LDAP = True` in passhweb.ini, with LDAP or `HTACCESSFILE` in passhportd.ini), or set
`[Modules] ANONYMOUS_ADMIN = True` to keep the old behaviour knowingly (e.g. passhweb only
reachable through an authenticating reverse proxy). **Existing installations without LDAP must
choose one of them after the update.**
Tests: `test_no_anonymous_admin_by_default`, `test_anonymous_admin_opt_in`.

## S8 — killing arbitrary processes (Medium)

`/connection/ssh/disconnect/<pid>` killed any PID (and its children) owned by `passhport`: Apache
WSGI daemons, passhportd, other tools.

Fix: only PIDs of open sessions of this node (logentry without end date). Tests: `test_disconnect_*`.

## S9 — target root password change (High)

`Target.changepass` ran `ssh ... 'echo "root:<password>" | chpasswd'` through `os.popen`:
- the new root password was on a command line, visible with `ps` by every local user;
- hostname and SSH options went through the bastion's shell;
- passwords came from `random` (Mersenne Twister, predictable from previous outputs).

Fix: `subprocess.run` with an argument list, password given on stdin of `chpasswd`, `secrets`
for the generation. Tests: `test_changepass_password_not_on_command_line`,
`test_generatepass_uses_secrets`.

## S10 — access check through a shell (Medium)

`/target/checkaccess/<pattern>` ran `os.system("ssh ... <login>@<hostname> <options> ...")`.
Target fields are interpreted by the bastion's shell (a target hostname `x;<command>`).

Fix: argument list, `--` before the host. Test: `test_checkaccess_without_shell`.

## S11 — LDAP passwords in clear (High)

The service account and the user were bound (`auto_bind=True`) on a plain connection, STARTTLS
was requested **after** the bind: both passwords crossed the network in clear. A refused bind
also raised an unhandled exception (HTTP 500).

Fix: `[LDAP] LDAP_TLS = starttls` (default: STARTTLS before any bind), `ldaps` (TLS from the
start) or `none` (explicit). LDAP errors are refused cleanly. Test: `test_ldap_starttls_before_bind`.
If your LDAP server doesn't offer STARTTLS, use `ldaps` (port 636).

## S12 — files readable by every local user (High)

Session logs (everything typed on the targets, passwords included), the SQLite database and the
generated files were created with the default umask (0644/0775), and `/home/passhport` is
`o+rx`. Any local account of the bastion could read them.

Fix: `umask 027` in the `passhport` script (session logs, inherited by `passhport-connect.sh`)
and in passhportd. Existing files keep their mode: run once

```bash
# <db dir>: SQLALCHEMY_DATABASE_DIR of passhportd.ini (/home/passhport/var with
# SQLite, /var/lib/passhport on the Debian 11/12 installs)
chmod -R o-rwx /var/log/passhport <db dir>
chmod 640 /etc/passhport/*.ini && chgrp passhport /etc/passhport/*.ini
```

## S13 — predictable file in /tmp (Low)

`/tmp/passhport-expired-<user>` could be created beforehand by another local user (symlink to
a file of `passhport`). Moved to `/home/passhport/var/`.

## S14 — public default SALT (High)

The stored target root passwords (table `passentry`, the only data encrypted with it) use a key
derived from `[Database] SALT`, whose default value is public. With the database (see S12), they
can be decrypted.

Fix (`passhportd/app/salt.py`), at start, when `passhportd.ini` keeps the default value:

| Situation | SALT used |
|---|---|
| `SALT` set in passhportd.ini | that one, nothing else changes |
| `SALT_FILE` exists | the one of the file |
| no file, no stored password | a random SALT, written once in `SALT_FILE` (0600) |
| no file, passwords already stored | the default one, and a `SECURITY` warning |

`SALT_FILE` defaults to `<SQLALCHEMY_DATABASE_DIR>/passhportd.salt`. Changing the SALT with
stored passwords would make them unreadable, hence the last case: the warning says to set a
random value in passhportd.ini, knowing the stored passwords must then be entered again.

Things to know:

- **Backups**: `SALT_FILE` must be backed up with the database. Restoring a database without its
  file (or with another one) makes the stored passwords unreadable.
- **Several nodes sharing one database**: each node would generate its own file. Copy the file of
  the first node to the others (same owner, 0600) before storing passwords, or set the same
  `SALT` in every passhportd.ini. A synchronisation script is a follow-up (see below).
- The file is created atomically (temporary file then `link`): the WSGI processes starting
  together all use the same SALT.

Test: `app/tests/test_salt.py`.

## S15 — passhweb doesn't check passhportd's certificate (Low)

`verify=False` on every call to passhportd. Now `SSL_CERTIFICAT` of passhweb.ini is used, like
passhport-admin and the `passhport` script (the generated certificate covers `localhost`).

## S16 — CSRF (Medium)

Several state changing passhweb actions are GET requests (`/ajax/delete/...`,
`/ajax/connection/ssh/disconnect/...`): a link or image on another site, opened by a logged in
superadmin, triggered them. Session cookies are now `SameSite=Strict`, `Secure` and `HttpOnly`
(cross-site requests don't carry the session). The forms already have Flask-WTF CSRF tokens.

## S17 — ssh port forwarding allowed to every user (Critical)

The authorized_keys lines only had `command="..."`. A forced command doesn't stop forwarding:
`ssh -N -L 15000:127.0.0.1:5000 passhport@bastion` (or `-D` for a SOCKS proxy) opens no session,
so the command never runs, while the tunnel works with the default sshd settings
(`AllowTcpForwarding yes`). Any PaSSHport user could reach every host the bastion sees, without
the target ACLs, and above all the local passhportd API from 127.0.0.1, which is trusted (no
authentication, also with `[API] AUTH = token`): adding itself to every target, becoming
superadmin, reading the stored root passwords. Nothing was logged by PaSSHport. Reproduced in the
lab: `/user/list` answered 200 through `-L` and through `-D`.

Fix: every line is written by one helper (`utilities.authorized_keys_line`) as
`restrict,pty,command="..." <key>`. `restrict` (OpenSSH >= 7.2) forbids port, agent and X11
forwarding and `~/.ssh/rc`; `pty` gives back the terminal of the interactive menu. PaSSHport
uses none of them (the connection script runs `ssh -t` without `-A`; scp, sftp and rsync don't
need them). Editing and deleting a user recognize the lines written before (with or without the
options), so existing accounts keep working.

Existing installations: the lines already in the file don't change by themselves. Once the code
is updated, run `tools/updates_scripts/update202612.sh` (as root): it adds the options to the
PaSSHport lines only (lines added by hand are kept), keeps a copy of the file, and can be run
again. Defense in depth, recommended as well (protects lines added by hand too):

```
# /etc/ssh/sshd_config.d/passhport.conf
Match User passhport
    DisableForwarding yes
    PermitTunnel no
```

Check: `sshd -T -C user=passhport | grep -iE "forwarding|tunnel"`.

Test: `app/tests/test_authorized_keys.py`.

## S18 — several lines in an SSH key (Critical)

The format check (`sshpubkeys`) only reads the first line of a key, but the whole text was written
in `authorized_keys`. A second line was a key without PaSSHport's command: a shell as `passhport`,
without MFA nor access control. Any user able to log in to passhweb could do it with their own key
(before S2: with the key of anybody). Found by an external review of the 4.0.1 pull request.

Fix: keys with a line break or a control character are refused everywhere (create, edit, additional
key, security key enrollment), and only the first line of a key is ever written. Tests:
`test_multi_line_key_*` in `app/tests/test_authorized_keys.py`.

Check of an existing bastion: every line of `~passhport/.ssh/authorized_keys` must have the command
of PaSSHport and a key known by `passhport-admin user show <name>`.

## S19 — shell characters in user names and targets (Medium)

sshd gives the `command="... <name>"` of `authorized_keys` to a shell, and `passhport-connect.sh`
gave `ssh -p <port> <login>@<host>` to `script -c`, which runs a shell too. A name, login or host
such as `x;id` ran commands as `passhport`. Superadmins only.

Fix: new names are limited to letters, digits and `._@+=,:-` (existing users keep working); port,
login and host are quoted. The SSH options of a target stay free (see "Not fixed"). Tests:
`test_names_breaking_authorized_keys_refused`.

## S20 — accesses of a deleted user given to the next one (High)

The deletion of a user, a target or a group forgot some links (managers, parent groups, access
demands), and skipped one link out of two (lists changed while read). PostgreSQL refused the
deletion. SQLite accepted it, then gave the same id to the next object created: a new user got
accesses and groups of the deleted one.

Fix: `utils.delete_with_links()` removes every row with a foreign key to the object, whatever the
table. Migration `c4e8a1d6b9f2` removes the links already left behind. Tests: `test_delete.py`.

## Follow-ups

- **SALT on several nodes**: a script synchronising `SALT_FILE` (and the other per-node secrets)
  between the nodes of a cluster sharing one database.

## Not fixed (to decide)

- **Unauthenticated API**: by design, local only. Optional API tokens (`[API] AUTH = token`,
  given by `ssh passhport@bastion api-token` to superadmins) allow a remote passhport-admin:
  see docs/installation-and-configuration/api-remote-access.rst.
- **Installation scripts** (not modified as agreed): they keep the public SALT and the default
  passhweb.ini (`SECRET`, `LDAP = False`) and install `/etc/passhport/*.ini` world-readable.
  Proposed: generate SALT and SECRET, `chmod 640`, enable an authentication by default. (The
  crons and scripts no longer use `wget --no-check-certificate`: `tools/bin/passhportd-call`
  checks the certificate of passhport.ini. Crons copied by hand into `/etc/cron.d` must be
  copied again from `tools/crons/`.)
- **Target SSH options** are passed to ssh as is: a superadmin can set `ProxyCommand` (runs on
  the bastion). Acceptable for superadmins once S2 is fixed; a deny list could be added.
- **ControlPath** shared by all PaSSHport users (`~passhport/.ssh/mux`, not in `/tmp` any
  more: another local user could create the socket first): a multiplexed connection can be reused within 60 s by another user who has access
  to the same login@target. Low impact (access is checked before).
- `LOGINNOPWD` (login without password for one user) should be removed or documented as
  test only.
