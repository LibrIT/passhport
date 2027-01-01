# Changelog

All notable changes to PaSSHport are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Links point to the documentation in
this repository (published on [docs.passhport.org](https://docs.passhport.org)).

## [Unreleased]

### Added

- **Login with the SSO of your company** (Keycloak, or any OpenID Connect one), for the website: who is already logged in there is not asked anything here. `tools/bin/passhport-sso.sh on` checks each setting, then lets you try it alone in your browser, before anything changes for the users. The second factor of the SSO is accepted when the SSO proves it; else PaSSHport asks its own. Who is not in the SSO logs in on `/nosso`: the local accounts, and the users you choose. The SSO is down? `passhport-sso.sh off`, and SSH works anyway. The accesses and the superadmins stay in PaSSHport. See [Login with a SSO](docs/installation-and-configuration/sso.rst).
- **Who leaves the LDAP loses their accesses**, SSH included: PaSSHport looks twice an hour. The dashboard shows the deactivated users, to keep with a password of PaSSHport (local account), or to delete. Nobody is deactivated if the LDAP doesn't answer, or if many people disappear at once: the dashboard asks. On for a new installation, the update asks (`LDAP_CHECK` in `passhportd.ini`).
- **MCP: an AI chatbot (Open WebUI...) answers questions about PaSSHport**, for example "who went on web01 this week?" or "which accesses are not used any more?". Read only. Off by default: `tools/bin/passhport-mcp.sh on` gives the key of the chatbot, and asks two questions. Is the AI hosted in your company? Only then can it read the sessions, with the passwords which are in them: "did somebody change the configuration of the reverse proxies?", "were passwords typed in the command lines today?". Who can ask? The superadmins, or every user too, about their own accesses and sessions only. The administrators of the chatbot can read all that the AI can read. See [Ask an AI about PaSSHport](docs/installation-and-configuration/ai-chatbot.rst).
- **Remote desktop of the Windows servers**, through PaSSHport: the same accesses and second factor as SSH, the Windows password is never given to the users, and each session is recorded, with a video in the page Sessions. In the browser, or with the remote desktop of the computer: one command, `ssh passhport@bastion "passh-rdp --windows" | cmd`, or a launcher (Windows, Linux). Off by default: `tools/bin/passhport-rdp.sh on`, and targets of the type `rdp`. See [Remote desktop](docs/installation-and-configuration/remote-desktop.rst).
- **Login page:** your logo, a message, a contact for the people who can't log in, and the name of the bastion (production, test...): `[Login]` in `passhweb.ini`. The installation asks for the logo.
- **What's new, in the website:** this button shows the main features on the real pages, in a few bubbles, and waits for your command when there is one to type. Never mandatory: "Not now" puts it away. Each one gives an achievement, that only you see in your page, and ranks which open themes (the dark one is for everybody), also for the menu of SSH if you want.
- **My sessions:** the users can read their own sessions in the website: list, replay, search. On for a new installation, the update asks.
- **Direct commands** (`ssh passhport@bastion target command`): what they show is recorded too (the first 5 MB), to replay and search as the other sessions. What the user sends to the command is not.
- **Address of the user** of each connection, in the page Sessions and in the API (`address`), with "new" the first time a user comes from there. The connections from before the update have none.

### Changed

- **Breaking: a second factor is now mandatory to log in to the website**, for everybody. The one of your SSO counts. Without SSO, don't worry, it can be the SSH key they already have: after the password, the page gives the command to type (`passh-login`). The update sets it (`WEB_MFA = all` in `passhweb.ini`). Everybody locked out? `off`, and restart apache2: the next updates keep your choice.
- **Breaking: the commands of the bastion start with `passh-`**, and no target can any more. `ssh passhport@bastion passh-help` shows yours.

  | Before | Now |
  |---|---|
  | `web-login` | `passh-login` |
  | `ssh-config` | `passh-ssh-config` |
  | `add-key`, `rm-key` | `passh-add-key`, `passh-rm-key` |
  | `add-phone`, `enroll-key` | `passh-add-phone`, `passh-enroll-key` |
  | `api-token` | `passh-api-token` (also in `TOKEN_COMMAND` of `passhport-admin.ini`) |

- **Names of new targets:** only letters, digits and `._@+=,:-`, as for the users. The ones you have are kept.
- **The menu of SSH is a list which shrinks while you type**: a part of the name, of the address or of the comment, or a group. The servers used last are just above what you type, Enter goes back to the last one, and a typing error shows the close names. The number, the name and Tab work as before. `/theme` changes the colours, with the themes of the website. **Breaking:** a script which waits for the question "Type the number, name or hostname..." must use `ssh passhport@bastion target command` instead; without a terminal, the former list is still shown.
- **Login page:** redone, with one question per screen: the password, then the phone, the security key or the command `passh-login`. The last digit of the phone sends the code, a link to a server says where it goes, and a refusal says why.
- **No access to Internet needed:** the browsers don't load the font of passhweb from Google any more.
- **New installation:** it asks if it is for production (PostgreSQL) or a quick test (SQLite, `-q`). Before, PostgreSQL was installed but the database was always SQLite. The bastions already installed don't change.

### Security

- **Direct commands** (`ssh passhport@bastion target command`): stricter. Update as soon as you can.
- **Passwords of a target, in the website:** the second factor is asked, as for a terminal.
- **Lists of the users and groups, in the website:** only for the superadmins and the managers.
- **`passh-add-key` and `passh-rm-key`**: who has a security key must use it, the grace time is not enough any more.
- **Website:** it can't be shown inside the page of another site, the browser keeps nothing of the pages, and a session ends for good with "Log out".
- **Deleted users:** their open sessions are closed.
- **New installation:** the key of the bastion for `root@localhost` only works from the bastion itself.
- Shared connections of ssh are not in `/tmp` any more, and `passhportd.ini` is only readable by root and passhport.

### Fixed

- **Certificate of passhportd:** the installation made it for one year, then nobody could connect, SSH included. It is now for 10 years, and the update offers a new one. The admins get a mail 45 days before the end. `tools/bin/passhport-certificate.sh` shows its end, `passhport-certificate.sh new` makes a new one.
- **Connections log with PostgreSQL:** very long commands are in the log too. A connection which can't be written in the log is refused.
- **Restore on a new machine with PostgreSQL:** the password of the database is set from the backup.
- **Downloads and search in the recordings:** they can't slow down the connections any more. Two direct downloads at the same time at most.
- **Update of a very big log with PostgreSQL:** much faster.
- **Mails to the admins** with an accent in a name were lost.
- **Website with a big log or many users:** the dashboard, the lists and the page Sessions are much faster.
- **A page left open for hours** doesn't say any more that a change is done when it was refused. A wrong number in a form is told.
- **Reports by mail:** the weekly one works again, and the daily one on a day without connection.
- **`passhport-admin`** returns an exit status, for the scripts.
- **Several nodes:** the end of a session could close the one of another node. `passhport-sync-secrets.sh` copies the secret of the SSO too.
- **Update:** the Python packages are fetched before anything is changed. It works on a bastion without any user yet.
- **Installation:** it stops at the first error.
- **Access to the databases behind a reverse proxy:** the address comes from `mod_remoteip` of Apache, never from what the browser sends.
- **`passhport-backup.sh -o`** doesn't change the mode of a directory which already exists.

## [4.6.0] - 2026-12-31

passhweb is redone: the dashboard, the lists and the pages of the users, targets and groups.

### Added

- **Local accounts**, for the people who are not in the LDAP (contractors for example), with or without SSH key: tick "Local account" in the page of the user, and give them the code shown. They type it as password at their first login, then choose their password, kept in PaSSHport. A lost password: button "New code". They work next to the LDAP or an htaccess file, and a name which is in the LDAP is refused.
- **End of an account:** after this date, no SSH and no passhweb.
- **Hours of connection** of a user: paint the allowed hours on a week, in the page of the user.
- **Second factor of an account without SSH key:** the admin can impose the phone, or the security key. Without it, the user chooses, as before.
- **Warning in passhweb** 15 minutes before the end of an access, of an account or of the allowed hours. What is open is then closed.

### Changed

- **Users who manage nothing** only see, in passhweb, the targets they can access, and no more the other users.
- **End of an access:** the copies (scp, sftp, rsync) and the commands which are running are now stopped too, as the terminals already were.
- **Dashboard:** first what needs an admin (unreachable targets, users without MFA, accesses which end soon...), each with a link to the list. Then who is connected, the activity, the hours of the week and the state of the security. The other users get their servers, the last used first, with "Connect".
- **Lists of the users, targets and groups:** the state of each line, and figures at the top (unreachable, without MFA, not used for a long time...): a click on one filters the list. An access can be given without leaving the list.
- **Page of a user, a target or a group:** who can access what, by which group and until when, through the groups of groups too. Then the last sessions, the keys, the hours and the settings, each in its tab.
- **Guides:** one at a time, for the server and the system chosen. scp and rsync are ready to copy without `-O`.
- **REST API:** `GET /targets/<name>/access` gives everybody who can access a target. `mfa_method` of a user without SSH key is what the admin allows (`choice`, `totp`, `fido2`), `phones` and `browser_keys` say what they use.
- **Messages of passhweb:** the errors stay on the page until they are closed.

### Fixed

- **Search in the recordings:** a command is found even if a character was corrected while typing it, or if Tab rang the bell.

## [4.5.0] - 2026-12-28

### Security

- **Security flaws in passhweb:** 3.0.0 and 4.1.0 are affected, the update is recommended. After it, check the list of the superadmins.

### Added

- **Names proposed in passhweb** when you attach users, managers, targets or groups: type a part of the name, then Enter or a click.
- **REST API** (`/api/v1`): users, targets, groups, accesses and connections in JSON, for the scripts of the admins ([documentation](docs/installation-and-configuration/api.rst)). `GET` never changes anything.
- `passhport-admin` and passhweb use this REST API: they need a passhportd of the same version.
- **API tokens which only read:** `ssh passhport@bastion api-token read`.
- **Search in the recordings of the sessions** (page "Sessions", superadmins only): choose a target and type a text, the answer gives the sessions where it was displayed, with a link to the replay.
- **SSH in the browser:** button "Connect" next to the servers in passhweb, no SSH client needed. It starts the same script as `ssh bastion server`: same accesses, same recording and replay. The second factor is always asked, then not again during `GRACE_MINUTES` (`FIDO2_GRACE_MINUTES` with a security key). Asked at the installation (default: yes) and at the update (default: no), or `tools/bin/passhport-webssh.sh on|off`. An update closes the open terminals: don't start it from one of them. Made with [xterm.js](https://xtermjs.org) and [terminado](https://github.com/jupyter/terminado).
- **Accounts without SSH key**, for the people who only use passhweb (needs SSH in the browser): leave the key empty when you create the user, and give them the code shown. At their first login they type their password, this code, then choose: a code from their phone, or a security key. Add an SSH key to open SSH to them, remove the last key to close it.
- **Security key in the browser** (YubiKey or any other FIDO2 key, Windows Hello, Touch ID): the second factor of passhweb is a touch, no more `ssh web-login`. It is proposed after a `web-login`, and at the first login of an account without SSH key. The browser needs the name of the bastion (not its address) and a certificate it trusts: without them, nothing changes. An admin removes a lost key in the page of the user. Made with [python-fido2](https://github.com/Yubico/python-fido2).
- **State of the targets**, on the home page of passhweb: how many don't answer any more, and the share of each distribution. Each line opens the list of its targets, with their last connection: the old ones are easy to find, and to delete several at once. PaSSHport checks all the targets in the background after an update, then every week, and with the button "Check again": one try, 2 seconds for a server which doesn't answer, 50 servers at once. Export as CSV. The end of a terminal session also refreshes its target. `/etc/os-release` is read, nothing is written on the targets.
- **Files in the browser** (page "Files", needs SSH in the browser, off by default: `tools/bin/passhport-webssh.sh files on`): open the folders of a server, download files and whole folders (as a zip file), send files and folders by dropping them on the page or on one of its folders. Same second factor as the terminal, same accesses as `sftp` through the bastion. Each copy is written in "Sessions" and in the log: who, which file, its size. Nothing is stored on the bastion, an existing file is only replaced after a question.
- **Replay of the sessions in passhweb** (page "Sessions", superadmins only): search by user, target and date, then play, go back and forward, change the speed and the size of the text, skip the idle times (more than 2 seconds): a session of several hours is often read in a few minutes, with its real time next to the player. An open session can be read too: the recordings are now written at once. No more `scriptreplay` on the bastion. Each reading is written in the log of passhportd, with the name of the reader. Player: [asciinema-player](https://github.com/asciinema/asciinema-player).
- **Retention of the logs, for the GDPR** (`[MISC] LOG_RETENTION_DAYS`): the connections and the recordings of the sessions are deleted after 365 days on a new installation. An update asks, the default answer keeps everything. The date of the last connection of a user to each target is kept. The backups are not changed.

### Changed

- **The former API is removed** (`/user/list`, `/target/create`...): a script which used it must use the REST API. What PaSSHport keeps for itself is now in `/internal`, closed to the API tokens. With several nodes, update them together. During the update, the new SSH connections are refused until passhportd restarts.
- **Download of a file from the page of a target** (without the page "Files"): the second factor is asked, as for the terminal, and the download is written in "Sessions".
- **Menu of passhweb:** in groups (people, servers, help). The page "Administration" is removed: the open sessions are at the top of the list in "Sessions", with "Replay" and "Disconnect", the SSH keys of the targets in "Targets".
- **Home page of passhweb:** a box lists the users not connected for more than 30 days, with the number of days, the longest first. It replaces the line "Users not connected for 90 days".

### Fixed

- A user whose log size limit is 0 ("no limit") had their sessions cut.
- passhweb: adding or removing the members of a group whose name has a space or an accent.
- **Summary of the update:** "Done" only lists what the update did. What was already right is no longer listed.
- **Update refused by git** (local branch with its own history, after a change of repository): it is checked before any change, with the command to repair. The code was left on the old branch.

## [4.1.0] - 2026-12-25

First published version since 3.0.0: read also the changes of 4.0.1 and the [breaking changes of 4.0.0](#-breaking-changes) below. The update from 3.0.0 is direct.

### Added

- **Alerts** (`[NOTIFICATIONS] ALERTS`): a mail to the admins when a user connects after 90 days without connection (`ALERT_UNUSED_DAYS`), and when a user connects to a target for the first time. Also in the log of passhportd. Nothing is blocked.
- **The users change their SSH key themselves** (`[SSHKEYS] SSH_KEY_SELF_SERVICE`): `ssh -t passhport@bastion add-key` asks for the new public key, `rm-key` removes the old one. The second factor is asked as for a login, the admins get a mail, and a key can only be removed once another one is known to work.
- **Age of the SSH keys:** PaSSHport stores the date of every key. The keys older than 2 years (`[SSHKEYS] SSH_KEY_MAX_DAYS`) are listed in red on the dashboard. Optional reminder (`SSH_KEY_REMINDER`): a message for the user with SSH and in passhweb, and a monthly mail to the admins. Nothing is blocked (#389).
- **Active by default on a new installation:** a second factor chosen by each new user, the one of passhweb for the superadmins, the grace time of the security keys and one SSH key per target. An update explains each novelty and asks: the default answer never changes the behaviour.
- **Installation:** the first administrator is always created, ready for SSH and passhweb.
- **First key put by PaSSHport:** on a target without key, the session of a user who typed a password is used to install it.
- **One SSH key per target**, replaced every 30 days (`TARGET_KEY_DAYS`) at the end of a session: a stolen key of the bastion no longer opens every target. The previous key is only removed once the new one is tested, and kept in the database for the targets restored from a snapshot: such a target gets a new key at the end of the next session, and the admins a mail with the name of the user. Nothing is changed before the creation of a rescue key, shown once, to save offline ([guide](docs/installation-and-configuration/target-keys.rst)).
- **Grace time of the security keys** (`[MFA] FIDO2_GRACE_MINUTES`, off by default): after a login with their security key, the classic SSH keys of a `fido2` user are accepted from the same address for this delay ([guide](docs/installation-and-configuration/mfa.rst)).
- **New home page in passhweb:** activity of the bastion for the superadmins (connections, most used targets, users who connected for the first time, list of the superadmins, accesses about to end, unused accounts); accesses and last connections for the others.
- **Guides in passhweb:** commands ready to copy for Windows, Linux and macOS (connect, SSH configuration, scp, rsync, change a key, second key, security key), with the servers of the user.
- **SSH keys of a user in passhweb:** the user page lists all of them, a superadmin can add and remove keys (second computer, spare security key). It was only possible with `passhport-admin`. Any key can be removed, except the last one.
- **Second factor for passhweb** (`[Modules] WEB_MFA` in passhweb.ini, off by default; `superadmins` recommended): after the password, the TOTP code of the user, or a code given by the new command `ssh -t passhport@bastion web-login` ([guide](docs/installation-and-configuration/mfa.rst)). Sessions then last 8 hours at most (`SESSION_HOURS`).
- **Second phone for the `totp` users:** `ssh -t passhport@bastion add-phone`, with a code of the first one. An admin can remove a lost phone in passhweb, the other one keeps working ([guide](docs/user-side-usage/mfa.rst)).
- **Warning for a lone superadmin with a single key or phone** in passhweb, with a guide for the superadmins: spare key, second superadmin, what to do when locked out.

### Security

- **passhweb: users can no longer change their own SSH key** (the field was read-only, the server accepted it): the password of the web interface must not be enough to open SSH. Superadmins still change the keys.
- **Superadmin rights:** each change is written in the log of passhportd and notified.
- **passhweb: wrong passwords are limited:** 10 failures by login and address, then 15 minutes of wait.
- **passhweb: after the login,** the browser can only be sent to a page of passhweb.

### Changed

- **New installations on Debian 13 only:** `install_debian_12.sh` is removed. A bastion already on Debian 12 can still be updated.
- **Debian 11 is no longer supported:** the Python packages need Python 3.10 or later. Upgrade the bastion to Debian 12 or 13 first; the update stops before any change to the database and gives the commands.
- **Enrollment of a security key:** the old SSH keys are kept instead of being removed. The classic ones are disabled: they only work during the grace time, or if the user leaves `fido2`. For the same reason, a `fido2` user can have classic SSH keys. Remove a lost security key by hand.

### Fixed

- **Usergroup in a usergroup:** its members have again the accesses of the group which contains it, lost since 3.0.0. *Impact:* they get these accesses back with the update. Check the subgroups on the pages of the usergroups.
- **passhweb says when an addition is refused**, with the reason (unknown user...): the page did as if it had worked.
- **Connection log after a deletion:** it keeps the name, "bob (deleted)", instead of "None". The names of the previous deletions are found again when the session file gives them without doubt. An open session of a deleted user stays in the live sessions, so that it can be closed.
- **Connections refused when several start at the same time** (deadlock in the database, PostgreSQL and MySQL), for the users of a targetgroup which contains another one: listing the accesses locked it.
- **Last connections of a user or a target:** the list was empty or incomplete under 500 connections.
- **Update of the installations made on Debian 12:** it stopped with "not managed by the migrations". The missing revision of the database is now found and repaired by the update.
- **Lost SSH key:** removing a key removes every line of `authorized_keys` which uses it, the ones changed by hand included.
- **Updates:** the summary only shows what is new since the previous version.
- **Users can open their own page in passhweb,** and see their SSH keys.
- **passhweb without the database module** no longer shows its texts and its empty list on the home page.

## [4.0.1] - 2026-12-22

### Security

- **A new user could get the accesses of a deleted one** (3.0.0 is affected), **with SQLite only**, the default database: the deletion left links behind, and SQLite gives the id of the last created user to the next one once it is deleted. Same for targets and groups. The update removes the links left by the old deletions; check the accesses of the users created just after a deletion.
- **SSH keys left in `authorized_keys` without their user** (old backup restored, line added by hand) opened the next account created with the same name. They are now removed when a user is created, renamed or deleted.
- **PostgreSQL is not affected by the first point**, but it refused these deletions: the SSH key was removed, the user stayed in the database with their accesses. Check the list of the users, and delete again the ones who should be gone.
- **SSH keys on several lines are refused** (critical, 3.0.0 is affected): a user able to log in to passhweb could add a line to `authorized_keys` and get a shell on the bastion, without MFA nor access control. Check the lines you don't know in `~passhport/.ssh/authorized_keys` ([audit](docs/dev/security-audit.md), S18).
- **Shell characters in new user names are refused** (`;`, `$`, `'`...), and the login and host of a target are quoted: they were read by a shell on the bastion (S19). Only superadmins can set them.

### Fixed

- **Deletion of a user, a target or a group attached to something:** it was refused with PostgreSQL (error 500 in passhweb, without any message). All its links are now removed with it, the attached objects are kept. passhweb first shows what is attached, and gives the reason of a refusal.
- **Security key enrollment:** the `ssh-keygen` command shown by the menu failed in Windows PowerShell (`~` not expanded).
- **Accesses with an expiration date:** the interactive session gave the date to the target as a command, and closed at once.
- **Quotes, backslashes and line breaks in comments** no longer break the lists of passhweb and the JSON of the API.
- **Unknown target:** the message gives the name typed and the reason, instead of "Error on target definition".
- **Documentation for Windows:** `scp` of Windows ([scp](docs/user-side-usage/scp.rst)), and how to save the `ssh-config` file from PowerShell ([connect](docs/user-side-usage/connect_to_passhport.rst)).

### Changed

- **Security key enrollment in one line:** PaSSHport shows a single line to paste in the same window (PowerShell, Linux, macOS). It creates the key and registers it with the new command `ssh passhport@bastion enroll-key`; the public key is no longer copied by hand ([user guide](docs/user-side-usage/mfa.rst)).

## [4.0.0] - 2026-12-21

Since 2026, PaSSHport is co-developed with AI.

Major version: it contains breaking changes. Changes since 3.0.0.

### ⚠ Breaking changes

Details and actions: [upgrade guide](docs/installation-and-configuration/upgrade.rst#breaking-changes).
The update script checks most of them and proposes the fix.

- **passhweb refuses every login when no authentication is configured.**
  - *Impact:* before, anybody reaching passhweb was superadmin. After the update, nobody can log in to passhweb until LDAP or an htaccess file is configured. The SSH bastion is not affected.
  - *Action:* the update offers to create an htaccess login; or enable LDAP. Test setups only: `ANONYMOUS_ADMIN = True`.
- **passhweb sessions: new session key, HTTPS-only cookies, CSRF token.**
  - *Impact:* everybody is logged out once. Over plain HTTP the login no longer holds. Scripts posting to passhweb forms get 400.
  - *Action:* serve passhweb over HTTPS (the default Apache setup); plain HTTP test setups: `COOKIE_SECURE = False`.
- **passhweb checks the certificate of passhportd.**
  - *Impact:* an expired certificate, or one that doesn't name `PASSHPORTD_HOSTNAME`, makes every passhweb page fail.
  - *Action:* renew it ([renew-certificate](docs/installation-and-configuration/renew-certificate.rst)).
- **LDAP: STARTTLS before any bind** (`LDAP_TLS = starttls` by default).
  - *Impact:* LDAP logins fail with a server without STARTTLS.
  - *Action:* `LDAP_TLS = ldaps`, or `none` (not recommended).
- **scp -O and rsync paths: only letters, digits and `._@:/~+=,%-`.**
  - *Impact:* copying a file whose path has spaces, quotes, accents or shell characters through the bastion is refused (they allowed commands on the bastion).
  - *Action:* rename, or use scp without `-O` (sftp), which has no such limit.
- **Exit status of scp, sftp, rsync and direct commands is the one of the target; PaSSHport messages go to stderr.**
  - *Impact:* scripts, crons and CI jobs checking `$?` now see real failures: a job that "succeeded" while its copy failed now fails. stdout only carries the output of the command.
  - *Action:* check the scripts that go through the bastion.
- **User names: only letters, digits and `._@+=,:-`.**
  - *Impact:* creating or renaming such a user is refused. Existing users keep working.
- **authorized_keys lines start with `restrict,pty,`.**
  - *Impact:* `ssh -L/-R/-D/-W`, agent and X11 forwarding through the passhport account stop working: no more tunnels, no ProxyJump (`ssh -J passhport@bastion`). These connections were never recorded by PaSSHport.
  - *Action:* done by the update.

### Migration

- **Supported path:** updates from 3.0.x, with SQLite or PostgreSQL ([upgrade guide](docs/installation-and-configuration/upgrade.rst)).
- **From 3.0, one command**, as root, with `curl` installed (the 3.0 script doesn't know the new steps):
  `bash <(curl -fsSL https://raw.githubusercontent.com/LibrIT/passhport/master/tools/bin/update-passhport.sh) -r master`
- **Next updates, one command:** `tools/bin/update-passhport.sh`, or `git pull` then `tools/updates_scripts/update-latest.sh`.
- **What it does:** backup, code, `requirements.txt` (new: `pyotp`, `qrcode`), database migrations (head `e7a1c4b9d2f6`), version scripts (authorized_keys hardening), restart, then one question per new feature with its impact (passhweb login, sshd `DisableForwarding`, TOTP key file, MFA), checks, and a summary of what is left to do.
- **No ini key is required.** Every new setting has a default.
- **Older versions (before 3.0):** mark the database at its revision first ([older versions](docs/installation-and-configuration/upgrade.rst#older-versions)).

### Added

- **Per-user multi-factor authentication.** See [mfa](docs/installation-and-configuration/mfa.rst) and [user guide](docs/user-side-usage/mfa.rst).
  - Methods:
    - `none` (default);
    - `totp`: a phone application, with a QR code enrollment in the SSH menu;
    - `fido2`: security keys, `verify-required`;
    - `choice`: the user picks TOTP or a security key at first login.
  - TOTP secrets are encrypted with a separate key file. There is anti-replay, a lockout after wrong codes, and a self-service enrollment window.
  - A grace window lets scp, rsync and direct commands through after a code typed in the menu.
  - KEEPCONNECT returns to the menu without a new code.
  - Admin commands: `passhport-admin user create --mfa`, `user edit --newmfa`, `user mfareset`, `user mfaunlock`.
  - Batch assignment: `user setmfa <method> --usergroup=G [--dry-run] [names]`, `POST /mfa/batch`.
  - passhweb: method, state, Reset MFA and Unlock on the user page; "MFA of the members" on the usergroup page.
- **Several SSH keys per user**: several security keys for a fido2 user (spare key), or a second computer: `passhport-admin user addkey | rmkey | listkeys`, `/user/sshkey/*`.
- **scp without `-O`, sftp, sshfs and rsync through the bastion**, through a relay to the target ([scp](docs/user-side-usage/scp.rst)).
- **`ssh passhport@bastion ssh-config`**: a ready-made `~/.ssh` configuration with one `Host` per target ([connect](docs/user-side-usage/connect_to_passhport.rst)).
- **API tokens for a remote passhport-admin:** `ssh passhport@bastion api-token`, `[API] AUTH = token`, `TOKEN_COMMAND` in passhport-admin ([api-remote-access](docs/installation-and-configuration/api-remote-access.rst)).
- **Access expirations in passhweb:** a column and an editor on the attached users and usergroups, quick buttons, and an "Effective access" card. Changes are notified.
- **Guided update:** `tools/updates_scripts/update-latest.sh` brings any 3.0+ installation to the current code: version scripts in order, questions for the new features, checks, summary. `update-passhport.sh` (rewritten) runs it ([upgrade](docs/installation-and-configuration/upgrade.rst)).
- **Backup and restore:** `tools/bin/passhport-backup.sh` (database, configuration, every secret named by the configuration) and `passhport-restore.sh`.
- **High availability:** `tools/bin/passhport-sync-secrets.sh` copies the SALT file, the TOTP key file, the htaccess file and the passhweb session key to the other nodes, and compares the SALT of passhportd.ini.
- **`tools/bin/passhportd-call`:** passhportd calls from scripts and crons with the Python of PaSSHport: wget is no longer needed (curl stays, for the final check of the installers).
- **Generated SALT:** a random SALT is created in `SALT_FILE` while no target password is stored.
- **New settings:**
  - passhportd: `[MFA]` section, `[API]` section, `[LDAP] LDAP_TLS` and `LDAP_CA_FILE`, `[Database] SALT_FILE`, `[Network] DEBUG`;
  - passhweb: `[Misc] SECRET_FILE` and `COOKIE_SECURE`, `[Modules] ANONYMOUS_ADMIN`;
  - passhport: `SSH_CONFIG_HOSTNAME`, `SSH_CONFIG_PORT`.
- **Documentation:** upgrade guide, MFA admin and user guides, API remote access.

### Changed

- **Crons and scripts** call passhportd through `passhportd-call` instead of `wget`.
- **Installation scripts:** fixed Debian version in the headers; curl is installed.
- **Notifications:** `[NOTIFICATIONS] NOTIF_SMTP` is read (it is the key of `passhportd.ini`).
- **Files created by passhportd and the passhport script** are no longer readable by other local users (`umask 027`).

### Deprecated

- `[NOTIFICATIONS] SMTP`: use `NOTIF_SMTP`. The old key is still read when the new one is missing.
- Positional arguments of `update-passhport.sh` (`<passhport dir> <venv dir>`): still accepted.

### Removed

- The public default session key of passhweb (`SECRET = bsqdttyqiuceccmcmpgg`).
- The anonymous superadmin of passhweb when no authentication is configured (see breaking changes).
- The Werkzeug debugger of the standalone passhportd, which is now off unless `[Network] DEBUG = True`, and only on localhost.
- The dependency on `wget` in `tools/`.

### Fixed

- **Live SSH sessions** (passhweb): sessions whose end was never received stayed listed; `scp -O` sessions stayed open after the copy. The disconnect column had no title.
- **passhportd `/user/edit`:** a rename lost the other changes of the same request (MFA method, log size).
- **Deleting a user** now deletes its API tokens. SQLite reuses the ids.
- **The passhport script** writes passhportd errors to stderr. It gives a clear error instead of a traceback when the target settings can't be read.
- **scp -O:** error status on a wrong target. The target port and ssh options are used.
- **passhweb:** the session key survives restarts (its directory is created).
- **The live sessions cleanup** never closes a process it can't read.
- **Python 3 error handling and configuration typos** (e.g. `NOTIF_FROM`).

### Security

Details: [security audit](docs/dev/security-audit.md).

- **ssh forwarding forbidden** to PaSSHport users (`restrict,pty`). Before, `ssh -N -L/-D` reached any host the bastion sees, including the local API (S17).
- **Command injection** on the bastion through scp paths and file downloads (S4).
- **passhweb:**
  - session key in the sources (S1);
  - forms without authorization (S2);
  - `/config` (S3);
  - stored XSS (S6);
  - anonymous superadmin (S7);
  - killing arbitrary processes (S8);
  - CSRF on actions (S16): token on every POST, destructive actions are POST.
- **`eval()` on data** (S5); **access check through a shell** (S10); **target root password change** (S9).
- **LDAP passwords in clear** (S11): STARTTLS by default, optional certificate check.
- **Files readable by every local user** (S12); **predictable file in `/tmp`** (S13).
- **Public default SALT** (S14): a random SALT is generated, and a warning is shown when the default protects stored passwords.
- **passhweb now checks the passhportd certificate** (S15).
- **User names** that could add options or lines to `authorized_keys` are refused.
- **TOTP:** an atomic failure counter (no extra attempts with parallel connections), and a lockout ends the grace window.
- **choice → fido2:** the old keys are removed from authorized_keys before the database changes.

### Known limitations

- **v3.0.0 installer:** the Debian 12 installer of v3.0.0 doesn't run on Debian 13. Use the installer matching the distribution.

## [3.0.0] - 2026-04-29

See the [release](https://github.com/LibrIT/passhport/releases/tag/v3.0.0) and the git history.
