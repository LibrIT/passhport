# PaSSHport: per-user MFA (none / totp / fido2) — architecture

> The addresses named here are the ones of the version 4.0. Since 4.5: `/api/v1` ([REST API](../installation-and-configuration/api.rst)) and `/internal`.

> Status: implemented on `feature/mfa` (lots 1 to 6, see §14 and §17). User and admin docs:
> `docs/installation-and-configuration/mfa.rst`, `docs/user-side-usage/mfa.rst`.

## 0. Context

Every user logs in to the same Unix account `passhport`. The user is identified by the line
`command="<PYTHON_PATH> <PASSHPORT_PATH> <username>" <key>` in `~passhport/.ssh/authorized_keys`.
A classic PAM MFA (google-authenticator…) therefore cannot work per user: MFA must happen either
**at the key level** (FIDO2, native OpenSSH) or **inside PaSSHport** (TOTP, checked by passhportd).
It is chosen per user: `mfa_method` ∈ {`none` (default), `totp`, `fido2`}.

Goal: without activation nothing changes — not a single byte of the existing `authorized_keys` lines.

## 1. Code review findings

| Assumption | Result |
|---|---|
| Single Unix account + `command=` | ✅ |
| `command=` line built in 3 places | ⚠️ **4 places**: `utilities.py::write_authorized_keys`, `user.py::generate_authorized_keys`, `user.py::update_authorized_keys` **and** `user.py::user_delete` (exact-text lookup) |
| `passhport/passhport` flow: target list, then menu or `direct_connection()` | ✅. `PASSHPORT_TARGET` without a command opens an **interactive TTY session** to the target (`ssh_direct_command` → `checkandconnect(..., "")` → `passhport-connect.sh`) |
| KEEPCONNECT runs `exec python passhport <user>` | ✅ only when `SSH_ORIGINAL_COMMAND` and `PASSHPORT_TARGET` are empty. Useful detail: `ssh.connect` does `os.execl(bash)` then `exec python`, so **the PID is the same** along the whole chain, and `SSH_CONNECTION` is inherited |
| `AcceptEnv PASSHPORT_TARGET` | ✅ documented in `docs/installation-and-configuration/make-passhport-more-transparent-for-user.rst` |
| Unauthenticated Flask API on localhost | ✅. In production it runs under Apache/mod_wsgi (several processes): **no in-memory state**, everything lives in the database |
| `User.__repr__` / `simplejson` | ✅. They feed `/user/show`, `/api/user/show` and `/api/user/list`, hence passhport-admin and passhweb |
| Single `sshkey`, `sshpubkeys==3.3.1` | ✅ |
| `cryptography` | ✅ **already a dependency** (46.0.7): Fernet is available without a new dependency |
| Tests | `passhportd/app/tests`, pytest (`pip install pytest`; the old nose tests are gone) |
| `requirements.txt` | Runtime: root `requirements.txt`. Tests: `pip install pytest` |
| Alembic head | `b9f2e6c9d1a3` (add_access_expiration) |

Pre-existing issues (fixed in `fix/preexisting-bugs`, before any MFA work): missing
`from sqlalchemy import exc` in `utilities.py`, `views.py` and `models_mod/target.py`; Python 2
`e.message` in every SQLAlchemy error handler (36 occurrences, `AttributeError` on Python 3);
undefined `name` in four error handlers; `app.logger.*(..., file=sys.stderr)` in
`models_mod/user.py` (`TypeError`: a user without a stored key hash broke `/api/user/*`);
`NOFIT_FROM` typo in `passhportd.ini`.

Re-evaluated, not changed: the `ControlPath=/tmp/socket-%u-to-%r@%h:%p` of `passhport-connect.sh`
is shared by all PaSSHport users (`%u` is `passhport`). Since the bastion uses the same key towards
targets for everybody and PaSSHport checks the access before connecting, reusing another user's
master connection gives no access beyond what the user already has. Low impact; can be hardened later.

## 2. Overview

```
                 ┌─────────── fido2 ───────────┐
client ─ssh──► sshd ── verify-required (PIN+touch) checked by sshd ──► passhport (unchanged)
                 │
                 └─────────── totp ────────────┐
                            passhport (script) ─┤ 1. valid MFA session? (KEEPCONNECT)
                                                │ 2. menu: getpass → POST /mfa/totp/verify
                                                │ 3. anything else: grace window
                                                └─► passhportd (encrypted secret, anti-replay, lockout)
```

- **fido2**: entirely enforced by sshd. PaSSHport only accepts `sk-*` keys and writes
  `verify-required` in the line. No change in the script.
- **totp**: the script only **collects** the code and the connection identity. passhportd alone
  decides.
- The only trusted inputs on the script side are `sys.argv[1]` (set by `command=`),
  `SSH_CONNECTION` / `SSH_CLIENT` (set by sshd) and `os.getpid()`. `PASSHPORT_TARGET` and every
  other variable are client-controlled and **never take part in an MFA decision**.

## 3. Data model

### 3.1 `user`: new column (lot 1)

| Column | Type | Default |
|---|---|---|
| `mfa_method` | `String(10)`, NOT NULL | `server_default='none'` |

Existing users get `none` through the migration's `server_default`. Only admins (API, CLI,
passhweb superadmin) can change it; users never can.

### 3.2 New table `user_sshkey` (lot 2): several keys per user

| Column | Type | Role |
|---|---|---|
| `id` | Integer PK | |
| `user_id` | FK `user.id` (ON DELETE CASCADE), index | |
| `sshkey` | `String(5000)`, NOT NULL | |
| `sshkeyhash` | `String(64)`, unique, index | Same format as `user.sshkeyhash` |
| `comment` | `String(500)` | Label (e.g. "backup YubiKey") |
| `created_at` | DateTime | |

`user.sshkey` stays the **primary key** of the user (backward compatibility: every existing client
keeps working). Additional keys live in `user_sshkey`. Each key (primary or additional) gets its own
authorized_keys line with the same `command=` (same username) and the same options. Key uniqueness
is checked across both `user.sshkeyhash` and `user_sshkey.sshkeyhash`. The fido2 rule (§5.2) applies
to **every** key of the user.

### 3.3 New table `mfa_totp` (lot 3), 1-1 with `user`

The secret is isolated in its own table: `User.__repr__` / `simplejson` never see it, and a future
generic `User` serializer cannot leak it.

| Column | Type | Role |
|---|---|---|
| `user_id` | Integer, PK, FK `user.id` (ON DELETE CASCADE) | |
| `secret` | `String(255)`, NOT NULL | Fernet token of the base32 secret |
| `confirmed` | Boolean, default False | Enrollment confirmed with a code |
| `created_at` / `confirmed_at` | DateTime | |
| `enroll_before` | DateTime, nullable | Self-service enrollment deadline (§6.2) |
| `last_counter` | BigInteger, nullable | Anti-replay: last accepted TOTP step |
| `failed_count` | Integer, default 0 | Consecutive failures |
| `locked_until` | DateTime, nullable | Lockout (§6.4) |

### 3.4 New table `mfa_session` (lot 3)

| Column | Type | Role |
|---|---|---|
| `id` | Integer PK | |
| `user_id` | FK `user.id` (CASCADE), index | |
| `node_name` | String(120) | `NODE_NAME` of the node that validated |
| `ssh_connection` | String(128), index | Full `SSH_CONNECTION` (`cip cport sip sport`) |
| `pid` | Integer | PID of the `passhport` script, stable across the KEEPCONNECT relaunch |
| `client_ip` | String(45), index | Extracted from `SSH_CONNECTION`, used by the grace window |
| `verified_at` | DateTime, index | |
| `expires_at` | DateTime, index | `verified_at + MFA_SESSION_MAX_HOURS` |

A session is valid if it matches exactly (user, node, ssh_connection, pid) and `expires_at > now`.
Binding to the **PID** in addition to the TCP 4-tuple rules out a source port reused later behind the
same NAT. The PID is stable across the KEEPCONNECT relaunch (exec chain) but different for any new
connection.

Expired sessions are purged at every check **and** by a `/mfa/session/purge` endpoint called from
`tools/bin/garbage-collector.sh` (§7).

### 3.5 Migrations

- `xxxx_add_user_mfa_method.py` (lot 1), `down_revision = 'b9f2e6c9d1a3'`: `add_column` with
  `server_default='none'` (SQLite and PostgreSQL).
- `yyyy_add_user_sshkey.py` (lot 2): `user_sshkey` table and indexes.
- `zzzz_add_mfa_totp_and_sessions.py` (lot 3): both tables and indexes.
- Full `downgrade()` each time, in the style of `b9f2e6c9d1a3`.

## 4. Configuration

### 4.1 `passhportd.ini`: new `[MFA]` section

Every value is read with `fallback=...` in `config.py`, so an installation without the section
behaves exactly as today.

```ini
[MFA]
# MFA method given to a user created without an explicit method (none|choice|totp|fido2).
# Only applied at creation: the per-user value set by an admin always wins
# (e.g. a deployment service account can stay "none").
DEFAULT_MFA_METHOD    = none
# Fernet key file (0600, owner passhport). One key per line: the first one
# encrypts, all of them are tried to decrypt (MultiFernet -> key rotation).
# NEVER reuse the [Database] SALT. Must be identical on every HA node.
TOTP_KEY_FILE         = /etc/passhport/mfa.key
TOTP_ISSUER           = PaSSHport
TOTP_DIGITS           = 6
TOTP_PERIOD           = 30
# Accepted drift in steps (1 = ±30 s)
TOTP_VALID_WINDOW     = 1
# Consecutive failures before lockout
TOTP_MAX_FAILURES     = 5
# Lockout duration in minutes, 0 = locked until an admin unlocks
TOTP_LOCKOUT_MINUTES  = 15
# Self-service enrollment deadline after activation (hours), 0 = no deadline
TOTP_ENROLL_HOURS     = 72
# Max lifetime of an MFA session: KEEPCONNECT relaunches in the same SSH
# connection don't ask again before this delay
MFA_SESSION_MAX_HOURS = 12
# Everything except the interactive menu (scp, direct commands, ssh -t bastion
# target, PASSHPORT_TARGET) is accepted for a totp user only if they validated
# a code in the interactive menu from the same client IP within this delay.
# 0 = always refused.
GRACE_MINUTES         = 60
# fido2: add verify-required (PIN + touch). False = touch only.
FIDO2_VERIFY_REQUIRED = True
```

The key is **never generated automatically**: with a shared database, two HA nodes would generate
two different keys. If `TOTP_KEY_FILE` is missing or unreadable, every TOTP operation fails closed
with a clear log message. The documentation gives the generation command:
`python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" > /etc/passhport/mfa.key && chmod 600 …`.
passhportd refuses a group- or world-readable key file and logs why.

### 4.2 `passhport.ini`

No change needed: the script reuses `NODE_NAME` (already there). The number of input attempts (3) is
a script constant; the real limit is the server-side lockout.

## 5. FIDO2 (lot 1)

### 5.1 authorized_keys line: single helper

In `passhportd/app/views_mod/utilities.py`:

- `authorized_keys_line(name, sshkey, mfa_method)` returns
  `command="<PY> <PATH> <name>" <sshkey>` for `none` and `totp` (since the forwarding fix, every line starts with `restrict,pty,`; **otherwise identical to
  today**), and `command="<PY> <PATH> <name>",verify-required <sshkey>` for `fido2` (without the
  option when `FIDO2_VERIFY_REQUIRED=False`; touch stays required by default for `sk-*` keys).
- `replace_authorized_keys_line(orig_name, orig_sshkey, new_line)` rewrites the file, replacing (or
  deleting when `new_line is None`) the line that **ends with `" " + orig_sshkey`** and whose options
  contain `PASSHPORT_PATH + " " + orig_name + '"'`. Matching no longer depends on the options, so
  switching `none` → `fido2` → `none` works. The existing "more than one line" warning is kept.
- `write_authorized_keys(name, sshkey, mfa_method="none")` uses the helper.
- `generate_authorized_keys`, `update_authorized_keys` and `user_delete` use the helper;
  `update_authorized_keys` also receives the MFA method.

### 5.2 Validation rules

- `sshkey_is_sk(key)`: true for `sk-ssh-ed25519@openssh.com` and
  `sk-ecdsa-sha2-nistp256@openssh.com`.
- `/user/create` accepts an **optional** `mfa_method` (default `DEFAULT_MFA_METHOD`). `fido2` with a
  non-sk key → 417
  `ERROR: fido2 MFA requires a sk-ssh-ed25519@openssh.com or sk-ecdsa-sha2-nistp256@openssh.com key`.
- `/user/edit` accepts an **optional** `new_mfa_method`, read with `form.get` so existing clients
  keep working. The final (method, keys) combination is checked: switching to `fido2` is refused if
  any key of the user is not `sk-*`, unless the same request provides an `sk-*` `new_sshkey` that
  replaces the only non-sk key. Changing the key of a `fido2` user to a non-sk key is refused.
- A method or key change rewrites the authorized_keys line(s). On a method change: `mfa_session`
  rows are purged, the `mfa_totp` row is **deleted** when leaving `totp`, then log + `notif()`.

### 5.3 Minimum versions

| Component | Minimum | Notes |
|---|---|---|
| sshd (bastion) | **OpenSSH 8.2** for `sk-*` keys, **8.4** for the `verify-required` option | Debian 11 (8.4p1) ✅, Debian 12 (9.2p1) ✅, RHEL 8 (8.0p1) ❌, RHEL 9 (8.7p1) ✅ |
| Linux client | OpenSSH 8.2 + libfido2 (8.4 recommended for the PIN) | `ssh-keygen -t ed25519-sk -O verify-required` |
| macOS | Apple's bundled OpenSSH is built **without** FIDO support (no middleware) | Use Homebrew's OpenSSH or an external SecurityKeyProvider |
| Windows | **Win32-OpenSSH ≥ 8.9p1** (through the WebAuthn / Windows Hello API) | The OpenSSH bundled with some Windows 10/11 builds is 8.1p1 (no FIDO): check your fleet. PuTTY does not support `sk-*` keys (to double-check at implementation time) |

### 5.4 Backup keys

Handled by lot 2 (§3.2): a fido2 user registers a second hardware key as an additional key. Losing
one key no longer locks the user out.

## 6. TOTP: passhportd backend (lot 3)

### 6.1 New modules

- `passhportd/app/models_mod/mfa.py`: `MfaTotp` and `MfaSession` models, imported in `app/models.py`.
- `passhportd/app/views_mod/mfa/{__init__.py, mfa.py}`: endpoints (§7), following the other
  `views_mod` packages.
- `passhportd/app/views_mod/mfa/totp.py`: pure functions, testable without Flask:
  `load_fernet()` (MultiFernet from `TOTP_KEY_FILE`), `encrypt_secret` / `decrypt_secret`,
  `new_secret()` (`pyotp.random_base32()`, 160 bits), `match_counter(secret, code, now)` (returns the
  matching step within ±`TOTP_VALID_WINDOW` or None, using `hmac.compare_digest`),
  `provisioning_uri()`, `ascii_qr(uri)`.

### 6.2 Self-service enrollment

1. An admin sets the user to `totp`. No secret yet: state "pending enrollment", `enroll_before`
   is set to now + `TOTP_ENROLL_HOURS`.
2. At the first **interactive** SSH login, the script sees `state=pending` and calls
   `/mfa/totp/enroll/start`. passhportd generates a secret (a new one on **every** call while not
   confirmed), stores it encrypted with `confirmed=False`, and returns the ASCII QR code, the base32
   secret (manual entry) and the `otpauth://` URI. The QR code is rendered by passhportd, so the
   client gets no new dependency.
3. The user types a code; `/mfa/totp/enroll/confirm` checks it, sets `confirmed=True` and
   `last_counter`, creates the MFA session, logs, and **notifies the admins**.
4. Once confirmed, **no endpoint ever returns the secret again** (`enroll/start` → 409).
5. Past `enroll_before`, self-service enrollment is refused: an admin reset opens a new window.
6. Admin reset (`/mfa/totp/reset`): deletes `mfa_totp` and the sessions; the user goes back to
   "pending" with a new deadline.

### 6.3 Verification

`/mfa/totp/verify`: user in `totp`, enrollment confirmed, not locked → `match_counter` → atomic
anti-replay:
`UPDATE mfa_totp SET last_counter=:c, failed_count=0 WHERE user_id=:u AND (last_counter IS NULL OR last_counter < :c)`
then check `rowcount == 1`. Safe across mod_wsgi processes and across nodes sharing the database.
On success an `mfa_session` row is created.

### 6.4 Lockout

Every failure (wrong **or replayed** code) increments `failed_count`. At the
`TOTP_MAX_FAILURES`-th failure, `locked_until = now + TOTP_LOCKOUT_MINUTES` (15 min by default;
far future if 0) → log + `notif(..., subject="PaSSHport MFA: user locked")`. While locked the answer
is always 403 `locked` **without evaluating the code**. Unlock: delay expiry, `/mfa/totp/unlock`,
or a reset.

### 6.5 Fail closed

For a `totp` user, any error (passhportd unreachable, key file missing, database error, unexpected
answer) means refusal. For `none` and `fido2`, the current behaviour is unchanged.

## 7. passhportd endpoints

Plain-text answers like the rest of the API (`utils.response`), JSON when the script needs several
fields. State-changing operations use POST.

| Method | Route | Parameters | Answers |
|---|---|---|---|
| GET | `/mfa/status/<name>` | — | 200 JSON `{"method": "none\|choice\|totp\|fido2", "state": "none\|pending\|enrolled\|expired", "locked": bool, "locked_until", "enroll_before", "grace_minutes"}`; 417 unknown user |
| POST | `/mfa/totp/enroll/start` | `name` | 200 JSON `{"qr": "...", "secret": "...", "uri": "..."}`; 409 already enrolled; 403 deadline passed or method is not totp |
| POST | `/mfa/totp/enroll/confirm` | `name, code, ssh_connection, pid, node` | 200 `OK` (session created); 403 `ERROR: invalid code` |
| POST | `/mfa/totp/verify` | `name, code, ssh_connection, pid, node` | 200 `OK` (session created); 403 `ERROR: invalid code` or `ERROR: locked until …` |
| POST | `/mfa/session/check` | `name, ssh_connection, pid, node` | 200 `OK`; 403 `NO` |
| POST | `/mfa/grace/check` | `name, ssh_connection` | 200 `OK`; 403 `NO`. The IP is extracted from `ssh_connection` server-side |
| GET | `/mfa/session/purge` | — | 200 `OK: <n> expired MFA sessions purged` |
| POST | `/mfa/totp/reset` | `name` (+ optional `author`, like `notif`) | 200 `OK: … MFA reset` |
| POST | `/mfa/totp/unlock` | `name` (+ `author`) | 200 `OK: … unlocked` |

Lot 2 adds `/user/sshkey/add` (POST `name, sshkey, comment`), `/user/sshkey/remove` (POST
`name, sshkeyhash`) and `/user/sshkey/list/<name>`.

The method is changed through `/user/create` (`mfa_method`) and `/user/edit` (`new_mfa_method`): no
dedicated endpoint, passhweb and passhport-admin reuse their forms.

`tools/bin/garbage-collector.sh` gets one more line calling `/mfa/session/purge`, like the existing
`checkandterminate` call.

**The API has no authentication.** What is guaranteed anyway: no endpoint creates an MFA session
without a valid code; no endpoint returns a confirmed secret; verification endpoints are bounded by
the lockout; check endpoints only answer yes/no. But **anyone able to call the local API can set a
user back to `none` anyway**: MFA does not protect against an attacker with local access to the
bastion (§11). If `LISTENING_IP` is not localhost this is even more critical, and the docs will say
so. API authentication (shared token, mTLS) is phase 2.

## 8. Integration in the `passhport/passhport` script (lot 4)

New module `passhport/mfa_utils/totp.py`, like `connections_utils` / `ui_utils`. It writes **only to
stderr**, except the prompts and the QR code in the interactive menu, which go to the TTY. It is
called in `__main__` **right after** the user-existence check and the `target_list == ['']` check,
**before** any output (expiration notice, Welcome, list) and any call to `direct_connection`.

```
status = GET /mfa/status/<user>             (failure -> refuse)
if method in (none, fido2) -> continue (no change)
else (totp):
  sshc = os.environ["SSH_CONNECTION"]       (missing -> refuse)
  pid  = os.getpid()
  if POST /mfa/session/check OK -> continue                       <- KEEPCONNECT relaunch
  elif interactive menu (no SSH_ORIGINAL_COMMAND, no PASSHPORT_TARGET):
      state == pending  -> enrollment (QR + 3 confirmation attempts)
      state == expired  -> "Enrollment window expired, contact an admin" -> exit 1
      locked            -> "Account MFA-locked until ..." -> exit 1
      else              -> 3 x getpass("MFA code: ") -> POST /mfa/totp/verify
  else (everything else, TTY or not):
      POST /mfa/grace/check OK -> continue
      else -> stderr "PaSSHport: MFA required. Log in interactively first
               (grace window: N min)" -> exit 1
```

- Only the interactive menu asks for a code. `ssh -t bastion target` and `PASSHPORT_TARGET` (with or
  without a command) go through the grace window like scp and direct commands. A pending enrollment
  can only be completed from the menu.
- `/mfa/status` unreachable → refuse. That is already the de facto behaviour: without passhportd the
  target list cannot be fetched and the script stops.
- `getpass` reads `/dev/tty`; Ctrl-C is handled by the existing `signal_handler`.

### Flow per case

| Case | none | fido2 | totp |
|---|---|---|---|
| Interactive menu | unchanged | PIN + touch asked by the SSH client before authentication, then unchanged | session/check KO → enrollment or code → session created → menu |
| KEEPCONNECT relaunch | unchanged | unchanged (no new SSH authentication) | same PID and `SSH_CONNECTION` → session/check OK → menu directly. Code asked again after `MFA_SESSION_MAX_HOURS` |
| `scp` | unchanged | PIN + touch (every scp connection) | grace OK → transfer; otherwise refusal on stderr, stdout untouched |
| `ssh bastion target cmd` | unchanged | PIN + touch | grace |
| `ssh -t bastion target` / `PASSHPORT_TARGET` without command | unchanged | PIN + touch | grace |
| `PASSHPORT_TARGET` + command | unchanged | PIN + touch | grace. The variable only selects the target, never the MFA decision |
| Client-side multiplexing (`ControlMaster`) | — | no new authentication | same `SSH_CONNECTION` but a **different** PID for each session → code asked again in the menu, grace otherwise |

## 9. passhport-admin and passhweb (lot 5)

**passhport-admin** (`passhport-admin/passhport-admin`, `manager/user.py`,
`manager/requests_functions.py`, `manager/prompt_functions.py`):
- `user create … [--mfa=<none|choice|totp|fido2>]` and `user edit … [--newmfa=<none|choice|totp|fido2>]`, also in
  prompt mode;
- `user mfareset [<name>]` (with confirmation) and `user mfaunlock [<name>]`;
- `user addkey [<name> <sshkey> [--comment=<comment>]]`, `user rmkey [<name> <sshkeyhash>]`,
  `user listkeys [<name>]` (lot 2 endpoints);
- all added to the `methods` list of `requests_object_method` and to the interactive mode;
- `user show`: `User.__repr__` adds `MFA: totp (enrolled | pending enrollment until … | locked until …)`,
  `MFA: fido2` or `MFA: none`, plus the additional keys. Never a secret.

**passhweb**: `simplejson()` adds `"mfa_method"`, `"mfa_state"` and the additional keys. `UserForm`
gets a `SelectField` `mfa_method`, editable by the superadmin only; `edit_form` sends
`new_mfa_method`. `boxes/user_form.html` shows the status, with "Reset MFA" and "Unlock" buttons
and the key list for the superadmin (new passhweb routes calling passhportd).
**MFA for the web login itself is out of scope (phase 2).**

## 10. Logging

Through `app.logger` (like the existing code), with a stable, greppable format:
`MFA <event> user=<name> method=<m> ip=<client_ip> node=<node> [detail]`.

Events: `enroll_start`, `enroll_ok`, `enroll_fail`, `verify_ok`, `verify_fail`, `replay`, `locked`,
`unlocked`, `reset`, `method_change(old→new)`, `key_added`, `key_removed`, `session_reuse`,
`grace_ok`, `grace_denied`, `key_error`. `locked`, `reset`, `method_change`, `enroll_ok`,
`key_added` and `key_removed` also trigger `utils.notif()` (honours `[NOTIFICATIONS]`, and `author`
when given). **Never** logged: the typed code, the secret, the URI.

## 11. Security analysis

**What MFA protects**: theft or copy of a user's SSH private key. With TOTP the phone is also needed;
with FIDO2 the key cannot be exported and requires presence + PIN.

**What it does not protect**:
- local access to the bastion (`passhport` or root account, or any process able to call the API on
  localhost): setting `mfa_method=none` or editing `authorized_keys` is enough;
- compromise of passhportd/database **and** of the Fernet key file;
- a compromised client machine during an open session (hijacking a multiplexed connection or an SSH
  agent);
- the password typed in passhweb (its second factor: `WEB_MFA`, see `views_mod/mfa/passhweb_login.py`);
- the targets themselves (the bastion→target key is unchanged).

**Bypass attempts and countermeasures**:

| Vector | Countermeasure |
|---|---|
| Forged environment variable (`PASSHPORT_TARGET` or other through AcceptEnv) | No decision uses any variable other than `SSH_CONNECTION`. The docs require `AcceptEnv PASSHPORT_TARGET` **alone** (never `AcceptEnv *`, never `SSH_*`) |
| Replay of an observed code | `last_counter` + atomic conditional UPDATE |
| Brute force | 10^6 combinations, 3 accepted steps, lockout after 5 failures, notification |
| Reusing an MFA session from another connection | Binding (user, node, `SSH_CONNECTION`, PID) + max lifetime |
| Grace window from the same IP (corporate NAT) | Grace is **per user**: the attacker needs the victim's key **and** the same public IP within 60 min. Admins can lower `GRACE_MINUTES` or set 0. Documented |
| `ssh -t` / `PASSHPORT_TARGET` used to skip the code | They never get more than the grace window gives scp, and pending enrollments can only be completed in the menu |
| Self-service enrollment by a key thief (key stolen **before** activation) | `TOTP_ENROLL_HOURS` deadline, `enroll_ok` notification to admins, reset. For high-risk accounts: activate, then enroll in front of an admin |
| Secret in database | Fernet, key in a separate 0600 file distinct from `SALT`; absent from `__repr__`, `simplejson` and every endpoint after confirmation; deleted when leaving `totp` |
| Clock drift | NTP mandatory on every node (±1 step window) |
| Bypassing fido2 by changing or adding a key | `/user/edit` and `/user/sshkey/add` refuse non-sk keys while the method is fido2 |
| Service accounts left in `none` | Explicit admin choice, visible in `user show` / passhweb for audit |
| `verify-required` removed by hand from authorized_keys | Out of model (local access). `generate_authorized_keys` regenerates correct lines |

## 12. High availability

- **Shared database (recommended, PostgreSQL)**: enrollment, anti-replay, lockout and grace are
  global. MFA sessions carry `node_name`, so a session is only valid on the node that created it —
  harmless, since a TCP connection stays on one node. Grace is global (same client IP, any node).
  **The same `TOTP_KEY_FILE` must exist on every node.**
- **Separate databases**: each node has its own state. The user would enroll once per node (different
  secrets, several entries in their app), anti-replay is per node (a code can be replayed on another
  node within 90 s), and so is the lockout. Documented as "supported, degraded". FIDO2 is not
  affected: it only depends on the authorized_keys line(s).
- `NODE_NAME` must be unique per node (reminder in the docs).

## 13. Dependencies

- Root `requirements.txt`: `pyotp` (2.9.x) and `qrcode` (8.x, pure Python; ASCII rendering needs no
  Pillow). `cryptography` is already there. The client script needs nothing new.
- Tests: `pytest`, not in `requirements.txt` (a bastion doesn't need it).

Exact versions pinned at implementation time.

## 14. Deliverable lots

0. **Pre-existing bugs** (`fix/preexisting-bugs`, separate PR, first): see §1.
1. **authorized_keys refactoring + FIDO2**: `mfa_method` migration, §5.1 helpers, §5.2 checks,
   optional create/edit fields, `DEFAULT_MFA_METHOD`, `__repr__`/`simplejson` (method only), tests.
2. **Several keys per user**: `user_sshkey` migration and model, `/user/sshkey/*` endpoints, one
   authorized_keys line per key, uniqueness across both tables, fido2 rule on every key, tests.
3. **TOTP backend**: `mfa_totp` / `mfa_session` migration, `models_mod/mfa.py`, `views_mod/mfa/*`,
   `[MFA]` section + `config.py`, logs and notifications, purge endpoint + garbage-collector line,
   dependencies, tests.
4. **`passhport` script**: `mfa_utils/totp.py`, enrollment, code prompt, KEEPCONNECT session, grace,
   stderr messages.
5. **CLI, passhweb, docs**: passhport-admin, passhweb, rst docs (activation, key generation,
   OpenSSH versions, AcceptEnv warning, HA), and an "AI-assisted development" note without naming a
   tool, at a place chosen by the maintainer.

Each lot works on its own, with MFA disabled by default.

Added at the maintainer's request (December 2026):

6. **`choice` method and batch assignment**: see §17.

## 15. Decisions (answers to the open questions)

| # | Question | Decision |
|---|---|---|
| 1 | TTY sessions outside the menu (`ssh -t bastion target`, `PASSHPORT_TARGET`) | Grace window, like scp and direct commands. Only the menu asks for a code |
| 2 | Default `GRACE_MINUTES` | 60 |
| 3 | Global "MFA required" switch | Replaced by `DEFAULT_MFA_METHOD`, applied at creation only. The per-user value set by an admin always wins (service accounts can stay `none`); users cannot change it |
| 4 | Self-service enrollment | 72 h deadline + admin notification on enrollment |
| 5 | Lockout | Temporary, 15 min (`0` = until an admin unlocks) |
| 6 | Leaving `totp` | Secret deleted; coming back means enrolling again |
| 7 | Several keys per user | Yes, for every method, as a dedicated lot (lot 2) right after lot 1 |
| 8 | Tests | New tests use current tooling (pytest). Existing nose tests will be rewritten later |
| 9 | Session purge | At every check + `/mfa/session/purge` endpoint called from `tools/bin/garbage-collector.sh` |
| 10 | Language | Everything in English |
| 11 | Pre-existing bugs | Separate branch/PR, done first |

## 16. Test plan

**passhportd unit tests** (pytest, new `app/tests/test_mfa_*.py` and `test_sshkeys.py` files,
in-memory SQLite, temporary Fernet key and authorized_keys file, frozen clock by passing `now`):
- authorized_keys helper: `none` line byte-identical to the old one; `fido2` line with and without
  `verify-required`; replace/delete across option changes; duplicate line warning;
  `generate_authorized_keys`;
- fido2 checks: create/edit with a non-sk key refused; sk key accepted; key + method changed in the
  same request; adding a non-sk key to a fido2 user refused;
- `create`/`edit` without the new fields: identical behaviour (backward compatibility);
  `DEFAULT_MFA_METHOD` applied only when no method is given;
- several keys: add/remove/list; one line per key; uniqueness across both tables; user deletion
  removes every line; login lookup by any key hash;
- TOTP: valid code at steps −1, 0, +1; refused at ±2; replay refused; older step refused; lockout at
  the N-th failure; no evaluation while locked; unlock; reset;
- enrollment: start → confirm; a second start regenerates the secret; start after confirmation →
  409; expired deadline;
- sessions: exact match; other PID → NO; other node → NO; expired → NO; purge endpoint;
- grace: same IP within the window → OK; other IP → NO; `GRACE_MINUTES=0` → NO;
- leaving `totp` deletes the `mfa_totp` row;
- no leak: the secret never appears in `/user/show`, `/api/user/show`, `/api/user/list` or the logs;
- missing or 0644 key file → fail closed;
- migrations: upgrade → downgrade → upgrade on a copy of an existing SQLite database; existing users
  end up in `none`.

**Manual end-to-end scenarios** (Debian 12 VM: bastion + one target):
1. `none` user: menu, KEEPCONNECT, scp, direct command, `PASSHPORT_TARGET` — all identical,
   authorized_keys unchanged (`diff`).
2. `fido2` with a YubiKey (`ed25519-sk`, `-O verify-required`): PIN + touch asked; plain ed25519 key
   refused; `FIDO2_VERIFY_REQUIRED=False` → touch only; second (backup) key works.
3. `totp` first login: QR → confirmation → menu; target → exit → KEEPCONNECT back to the menu
   **without** a code.
4. `totp`: new connection → code asked; 5 wrong codes → locked + email; unlock from the CLI.
5. `totp` + scp: no recent menu login → refused, scp shows the stderr message cleanly; after a menu
   login from the same IP → transfer OK; from another IP → refused; same for `ssh -t bastion target`.
6. `PASSHPORT_TARGET=x ssh -o SendEnv=PASSHPORT_TARGET …` → grace rules applied.
7. Same code replayed in a second connection within 30 s → refused.
8. HA: two nodes on one PostgreSQL database, enroll on A, connect on B → code asked, no re-enrollment.
9. passhport-admin `user show` and passhweb: method, state and keys shown, no secret.

## 17. `choice` method, batch assignment, implementation notes

### 17.1 `choice`

`MFA_METHODS = none, choice, totp, fido2`. `choice` means "MFA mandatory, the user picks": useful
for people whose equipment the admin doesn't know (contractors). PaSSHport has no notion of
"external user", so this is just a method an admin gives.

- State `pending` until the user chooses, `expired` after `TOTP_ENROLL_HOURS`. Like a pending
  `totp` user, a `choice` user has no grace window: only the interactive menu is accepted.
- Menu choice 1: the TOTP enrollment of §6.2 (`enroll/start` and `enroll/confirm` accept
  `choice`); the confirmation turns the user into `totp`.
- Menu choice 2: the user pastes the public key generated on their computer
  (`ssh-keygen -t ed25519-sk -O verify-required`). `POST /mfa/choice/fido2` (`name, sshkey`):
  sk-* key only, not used by another user; it **replaces every key of the user** (a classic key
  can't stay with fido2), the user becomes `fido2`, the authorized_keys lines are rewritten with
  `verify-required`, logged + notified. The current connection was opened with the old key, so the
  script stops and asks to reconnect with the security key. Nothing proves the pasted key belongs
  to the user: a wrong key only locks the user out (admin sets `choice` again).
- After the choice the user is `totp` or `fido2`; an admin sets `choice` again to allow a new choice.

### 17.2 Batch assignment

`POST /mfa/batch`: `method`, `usergroup` (members of its subgroups included) and/or `names`
(spaces or commas), `dryrun=1`, `author`. Nothing is applied if a name or the usergroup is
unknown. Users already on the method are listed as unchanged; with `fido2`, users having a
non-sk key are skipped (listed). Each change has the effects of a method change in `/user/edit`
(sessions purged, secret deleted when leaving `totp`, new enrollment window for `totp`/`choice`,
authorized_keys options), then one log line per user and one notification. The API has no caller
identity: "superadmin only" is enforced by passhweb; passhport-admin needs local or token access.

Clients: `passhport-admin user setmfa <method> [--usergroup=G] [--dry-run] [names]` (preview, then
confirmation) and the "MFA of the members" box of the passhweb usergroup page (Preview, Apply).

### 17.3 Differences with the sections above

- The enrollment deadline is `user.mfa_enroll_before` (not a `mfa_totp` column): it exists before
  any secret, and also serves `choice`. Set when the method becomes `totp`/`choice` (creation,
  edit, batch) and by a reset.
- The script module is `passhport/ui_utils/mfa.py` (not `mfa_utils/totp.py`), next to the other
  helpers. It gets `api_call`, `input`, `getpass` and `print` from the script, so it is tested
  without network.
- `/mfa/status` also returns `locked_until`, `enroll_before` and `grace_minutes` (the script prints
  the grace delay in its refusal message).
- An expired lockout resets the failure counter.
- `User.__repr__` (`user show`) prints `MFA: totp (enrolled)`, `MFA: choice (pending enrollment
  until ...)`, `..., locked until ...`; `simplejson` gives `mfa_method` and `mfa_state`. Never the
  secret.
- passhweb: method select on the user page (superadmins; a user editing their own page can't change
  it), state line, "Reset MFA" / "Unlock" box (`/ajax/user/mfa/reset|unlock/<name>`).
- Migration `e7a1c4b9d2f6` (after the merge revision `d4e8f1a2b3c5`). Checked upgrade → downgrade →
  upgrade on SQLite from `d4e8f1a2b3c5` (an older migration doesn't run on an empty SQLite database:
  pre-existing, out of scope).
- Dependencies: `pyotp==2.12.5`, `qrcode==8.3.1` (pure Python, ASCII rendering).
