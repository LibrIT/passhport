PaSSHport
=========
[![Documentation Status](https://readthedocs.org/projects/passhport/badge/?version=latest)](http://docs.passhport.org/en/latest/?badge=latest)

**An SSH bastion that answers one question: who can reach which server, and what did they do there?**

Your main sysadmin leaves the company. Are you sure all their SSH accesses are revoked? What about
the interns, the consultants, the contractor who came for two weeks? With SSH keys copied on
every server, nobody really knows. PaSSHport puts a single gateway in front of your servers,
switches, routers and appliances: users connect through it, accesses are granted and revoked in
one place, and every session is recorded.

Features
--------

- **Centralized access control**: users and targets (any SSH server or appliance), grouped in
  usergroups and targetgroups (roles: sysadmins, network team, supervision...). Revoke a user
  once, everywhere.
- **Session recording**: every session is logged and recorded, with the connection history per
  user and per target.
- **Transparent for the users**: `ssh`, `scp` (with or without `-O`), `sftp`, `sshfs`, `rsync`
  and direct commands go through the bastion; `ssh bastion ssh-config` gives a ready-made
  `~/.ssh` configuration so that `ssh <target>` just works.
- **Multi-factor authentication, per user** *(new)*: a TOTP code from a phone application, a
  FIDO2 security key (YubiKey, Windows Hello...), or the user's choice. Enrollment in
  self-service, batch assignment per usergroup.
- **Access expiration** *(new in the web interface)*: give an access until a date; sessions end
  when it expires.
- **Administration** from the command line (`passhport-admin`), the web interface
  (`passhweb`) or the REST API, also from a workstation with short-lived API tokens *(new)*.
- **Several SSH keys per user** *(new)*: second computer, spare security key.
- **Guided updates, backup and restore** *(new)*: one command updates, asks about the new
  features and lists what is left to do; secrets synchronization for high availability.

What makes it different
-----------------------

- **No agent on the targets**: PaSSHport only needs SSH access to them with its own key.
- **No change on the client side**: a standard OpenSSH client (Linux, macOS, Windows) is enough.
- **Independent of any directory**: works on its own (LDAP is optional, for the web interface).
- **One Unix account on the bastion**: all users log in as `passhport`; their SSH key tells who
  they are (forced command), which keeps the bastion simple to audit. Port, agent and X11
  forwarding are forbidden to them.
- **Open source** (AGPL v3), built only on open source components (OpenSSH, Python, Flask,
  Apache, PostgreSQL or SQLite).

Requirements
------------

- **Bastion**: Debian 11, 12 or 13 with OpenSSH server (≥ 8.2 for security keys, ≥ 8.4 for their
  PIN). The installation script adds Python 3, Apache with mod_wsgi and PostgreSQL or SQLite.
- **Users**: any OpenSSH client (≥ 7.8 for `ssh-config` and scp without `-O`; ≥ 8.2 with
  libfido2 for security keys, Windows ≥ 8.9).
- **Targets**: an SSH server accepting the public key of the bastion.

Quick start
-----------

On a fresh Debian 13 (use `install_debian_12.sh` or `install_debian_11.sh` on older versions), as
root, with curl installed:

```
bash <(curl -s https://raw.githubusercontent.com/librit/passhport/master/tools/install/install_debian_13.sh)
```

It installs everything, creates the `root@localhost` target and offers to create your first
user. Then, as the `passhport` user:

```
passhport-admin user create alice@example.com "ssh-ed25519 AAAA... alice@laptop"
passhport-admin target create web01 web01.example.com
passhport-admin target adduser alice@example.com web01
```

Put the bastion's public key (`/home/passhport/.ssh/id_ed25519.pub`) in
`~root/.ssh/authorized_keys` of `web01`. Alice can now connect:

```
ssh passhport@bastion          # menu with her targets
ssh -t passhport@bastion web01 # straight to web01
```

The web interface is on `https://bastion/`: configure its login first (LDAP or a password file,
see [Web interface login](docs/installation-and-configuration/installation-on-debian.rst)).
Next steps: [Getting started](docs/getting-started.rst).

Installation and deployment
---------------------------

- **Automated installation** on Debian 11, 12, 13: `tools/install/install_debian_*.sh` (above),
  [details and manual installation](docs/installation-and-configuration/installation-on-debian.rst).
- **Production with Apache and TLS**:
  [Apache/WSGI](docs/installation-and-configuration/apache-wsgi-for-production.rst),
  [PostgreSQL backend](docs/installation-and-configuration/use-postgresql-as-backend.rst),
  [certificate renewal](docs/installation-and-configuration/renew-certificate.rst).
- **Docker image** (build): `docker build -t passhport .` (Debian 13, installation script in
  container mode).
- **Several nodes** sharing a PostgreSQL database: same configuration and key files on every node,
  a unique `NODE_NAME` each (see the [MFA](docs/installation-and-configuration/mfa.rst) and
  [upgrade](docs/installation-and-configuration/upgrade.rst) pages).

Documentation
-------------

Full documentation: **https://docs.passhport.org** (sources in [`docs/`](docs/)).

- [Introduction](docs/introduction.rst) and [getting started](docs/getting-started.rst)
- [passhport-admin reference](docs/passhport-admin/index.rst)
- Users: [connect](docs/user-side-usage/connect_to_passhport.rst),
  [scp, sftp, rsync](docs/user-side-usage/scp.rst), [second factor](docs/user-side-usage/mfa.rst)
- Admins: [multi-factor authentication](docs/installation-and-configuration/mfa.rst),
  [remote administration with API tokens](docs/installation-and-configuration/api-remote-access.rst),
  [transparent connections (`PASSHPORT_TARGET`)](docs/installation-and-configuration/make-passhport-more-transparent-for-user.rst)

Upgrade and migration
---------------------

One command, as root. It backs everything up first, updates, asks about each new feature (with
its impact), and ends with a summary of what is left to do and how to go back if needed:

```
bash /home/passhport/passhport/tools/bin/update-passhport.sh
```

From 3.0.x, get the new update script once (the 3.0 one doesn't know the new steps):

```
su passhport -c "git -C /home/passhport/passhport fetch --tags origin"
su passhport -c "git -C /home/passhport/passhport show origin/master:tools/bin/update-passhport.sh" > /tmp/update-passhport.sh
bash /tmp/update-passhport.sh -r master
```

Read the **[upgrade guide](docs/installation-and-configuration/upgrade.rst)** first (breaking
changes, older versions, backup and restore) and the **[changelog](CHANGELOG.md)**.

License and contributing
------------------------

PaSSHport is free software, released under the [GNU Affero General Public License v3](LICENSE),
by LibrIT and its contributors.

Bug reports and feature requests: [GitHub issues](https://github.com/LibrIT/passhport/issues)
(templates provided). Contributions are welcome as pull requests on
[LibrIT/passhport](https://github.com/LibrIT/passhport); run the tests of the parts you change
(`python -m pytest` in `passhportd`, `passhport`, `passhweb` and `passhport-admin`).

Version 4.0 introduces AI-assisted development: since 2026, PaSSHport is developed with the
help of AI coding assistants. Every change is
reviewed, tested and validated by the maintainers before it is published.

Website: http://www.passhport.org
