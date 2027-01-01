# PaSSHport: open source SSH bastion with session recording

[![Release](https://img.shields.io/github/v/release/LibrIT/passhport)](https://github.com/LibrIT/passhport/releases/latest)
[![License: AGPL v3](https://img.shields.io/github/license/LibrIT/passhport)](LICENSE)
[![Documentation](https://readthedocs.org/projects/passhport/badge/?version=latest)](https://docs.passhport.org)

**Your main sysadmin leaves the company. Are you sure all their SSH accesses are revoked?
And the interns? The contractor who came for two weeks?**

With SSH keys copied on every server, nobody really knows. With PaSSHport, everybody goes through
one gateway: you decide who can reach which server, and you can replay what they did there.

![A user connects to the bastion with ssh, chooses a server and works on it](docs/images/readme/terminal.svg)

Paul works as usual. The session is recorded: an administrator can replay it, or find it by a word seen on the screen.

[Quick start](#quick-start) · [What you get](#what-you-get) · [Documentation](https://docs.passhport.org) · [Changelog](CHANGELOG.md)

## How it works

![Users connect to PaSSHport, which checks who they are, where they can go and until when, then opens and records the session on the server](docs/images/readme/how-it-works.svg)

- **Nothing to install on your servers.** They only have to accept the SSH key of the bastion.
- **Somebody leaves? Delete one user.** The servers never had their key.

## Keep your tools

```
ssh web01
scp backup.sql web01:/tmp/
rsync -a site/ web01:/var/www/site/
```

Nothing new? That's the point: **these commands go through PaSSHport.** No client to install, no new
command to learn. Your users add [one small SSH configuration](#quick-start), once, and everything
else happens on the bastion. No SSH client at all? A browser is enough.

## What it looks like

**Who can access this server, and why?** Directly or through a group, and until when.

![The users who can access a server, with the group which gives the access and its end date](docs/images/readme/who-can-access.png)

**What did they do there?** Replay the session, or search a word seen on the screen.

![Replay of a recorded SSH session in the browser](docs/images/readme/replay.png)

**What should I look at today?**

![Dashboard: unreachable servers, users without MFA, accesses about to end, activity and open sessions](docs/images/readme/dashboard.png)

## Quick start

You need a fresh Debian 13, and one server to connect to.

**1. Install the bastion**, as root ([read the script first](tools/install/install_debian_13.sh)):

```
apt install -y curl
bash <(curl -fsSL https://raw.githubusercontent.com/LibrIT/passhport/master/tools/install/install_debian_13.sh)
```

It first asks: production (PostgreSQL) or quick test (SQLite). At the end, it asks for your name, your SSH public key and a password: you are the first administrator.
It also shows a rescue key, once: save it in your password manager.

**2. Add a server and a user**, in the web interface (`https://bastion/`) or as the `passhport` user:

```
passhport-admin target create web01 web01.example.com
passhport-admin user create alice@example.com "ssh-ed25519 AAAA... alice@laptop"
passhport-admin target adduser alice@example.com web01 --expires-at=2027-03-31
```

**3. Let the bastion in:** add its public key, `/home/passhport/.ssh/id_ed25519.pub`, to
`/root/.ssh/authorized_keys` on `web01`.

**4. Alice connects.** The first time, she scans a QR code with her phone, or uses a security key:

```
ssh passhport@bastion            # the menu with her servers
ssh -t passhport@bastion web01   # then, straight to web01
```

Tired of typing the name of the bastion? `ssh passhport@bastion ssh-config` gives the configuration
which makes `ssh web01` enough.

Next: [getting started](https://docs.passhport.org/en/latest/getting-started.html), with groups and a real example.

## What you get

| | |
|---|---|
| **Access control** | Users and servers in groups, end date of an access, allowed hours |
| **Audit** | Recording, replay and search of the sessions, history by user and by server, alerts by mail, retention time (GDPR) |
| **Strong authentication** | Code from a phone (TOTP) or security key (FIDO2, Windows Hello), chosen for each user |
| **In the browser** | Administration, SSH terminal and file transfer, for people without an SSH client |
| **SSH keys** | One key per server, replaced automatically; age of the keys of the users |
| **Automation** | Command line (`passhport-admin`), [REST API](docs/installation-and-configuration/api.rst), tokens which only read |
| **Accounts** | LDAP or local accounts, for the contractors who are not in your directory |

It relies on the OpenSSH of your system, not on a rewritten SSH server.

## Is it for me?

**Yes** if you manage Linux servers, switches, routers, firewalls or appliances with SSH, and want
to host your bastion yourself.

**Not yet** if you need to record Windows desktops (RDP), Kubernetes or database queries: PaSSHport only does SSH.

## Requirements

- **Bastion:** Debian 13. The installation adds Apache and Python. You choose: PostgreSQL for production, SQLite for a quick test.
- **Users:** any OpenSSH client, on Linux, macOS or Windows, or a browser.
- **Servers:** anything with an SSH server.

## Update

One command, as root. It makes a backup, explains each new feature before asking, and ends with what is left to do:

```
bash /home/passhport/passhport/tools/bin/update-passhport.sh
```

From 3.0, or to go back: [upgrade guide](docs/installation-and-configuration/upgrade.rst).

## Written by AI. Driven by humans.

Since 2026, the code of PaSSHport has been written by AI agents. We are a small team: it allows us to fix
old problems, improve security and keep the documentation up to date, much faster than we could alone.

We decide what to build and how it should work. Every change goes through automated tests and is approved
by one of us before it is merged. We remain fully accountable for what we release.

## Help and contributions

- A question, a bug, an idea: [open an issue](https://github.com/LibrIT/passhport/issues).
- Pull requests are welcome. Run the tests of the part you change: `python -m pytest` in `passhportd`,
  `passhport`, `passhweb` or `passhport-admin`.

PaSSHport is free software ([AGPL v3](LICENSE)) by LibrIT and its contributors.
