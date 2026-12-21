Upgrade, backup and restore
===========================

This page describes how to update a bastion installed with ``tools/install/install_debian_*.sh``
(code in ``/home/passhport/passhport``, Python venv in ``/home/passhport/passhport-run-env``,
configuration in ``/etc/passhport``). The list of changes is in ``CHANGELOG.md`` at the root of
the repository.

Supported upgrades
------------------

============================= =============================================================
Installed version             Procedure
============================= =============================================================
3.0.x (and later)             ``update-passhport.sh``, below
older than 3.0                see `Older versions`_ first
============================= =============================================================

Updates from PaSSHport 3.0.0, with SQLite and PostgreSQL databases, are tested: update,
restore of the previous version, update again.

Before the update
-----------------

1. Read `Breaking changes`_ below: some of them need an action (passhweb authentication, LDAP).
2. Plan a short maintenance window: passhportd and passhweb are restarted, the SSH connections
   opened during the restart may be refused.

Update
------

As root, get the update script of the new version, then run it:

.. code-block:: none

    cd /home/passhport/passhport
    su passhport -c "git fetch origin"
    su passhport -c "git show origin/master:tools/bin/update-passhport.sh" > /tmp/update-passhport.sh
    bash /tmp/update-passhport.sh -r master

``-r`` gives the branch or the tag to install (e.g. ``-r <tag>``). Without ``-r``, the current
branch is followed. Other options: ``-k`` creates the TOTP key file of the MFA (see :doc:`mfa`),
``-y`` doesn't ask for confirmation, ``-n`` skips the backup (not recommended).

The script:

1. checks the installation: no local change in the code, a database managed by the migrations;
2. **backs up** the database, the configuration and the keys (``passhport-backup.sh``, below);
3. installs the new code (fast-forward only, never a merge);
4. installs the Python requirements (``requirements.txt``: new packages ``pyotp`` and
   ``qrcode``);
5. upgrades the database (migrations);
6. adds ``restrict,pty`` in front of the PaSSHport lines of ``authorized_keys``
   (``tools/updates_scripts/update202612.sh``: no port, agent or X11 forwarding);
7. lists the settings of the new version that your ``/etc/passhport/*.ini`` files don't have
   (their default value applies: nothing to do unless you want another value), and the crons
   still using ``wget``;
8. restarts Apache and checks that passhportd answers.

If a step fails, the script stops and prints the command that puts the previous version back.

Manual update
^^^^^^^^^^^^^

The same steps by hand, as root:

.. code-block:: none

    su - passhport -c "cd passhport && git fetch origin"
    su passhport -c "git -C /home/passhport/passhport show origin/master:tools/bin/passhport-backup.sh" > /tmp/passhport-backup.sh
    bash /tmp/passhport-backup.sh
    su - passhport -c "cd passhport && git checkout master && git merge --ff-only"
    su - passhport -c "passhport-run-env/bin/pip install -r passhport/requirements.txt"
    su - passhport -c "cd passhport/passhportd && ../../passhport-run-env/bin/python -c \
        'from app import app; from flask_migrate import upgrade; app.app_context().push(); upgrade(directory=\"migrations\")'"
    bash /home/passhport/passhport/tools/updates_scripts/update202612.sh
    systemctl restart apache2

Always install the requirements and run the migrations **before** restarting Apache: until
then, passhportd runs the previous code.

After the update
----------------

* **passhweb**: check that you can log in (see `Breaking changes`_).
* **sshd** (recommended): forbid forwarding for the PaSSHport account in
  ``/etc/ssh/sshd_config``, then ``systemctl restart ssh``:

  .. code-block:: none

      Match User passhport
          DisableForwarding yes
          PermitTunnel no

* **New features**, all disabled until you use them: per-user MFA (:doc:`mfa`), API tokens for
  a remote passhport-admin (:doc:`api-remote-access`), ``ssh bastion ssh-config``, scp without
  ``-O``, sftp and rsync (:doc:`../user-side-usage/scp`, needs ``AcceptEnv PASSHPORT_TARGET``,
  see :doc:`make-passhport-more-transparent-for-user`), access expirations in passhweb.
* **Crons** copied from ``tools/crons`` before this version call ``wget``: copy them again (they
  use ``tools/bin/passhportd-call``, no wget or curl needed) and set the recipient again.
* **SALT**: if ``[Database] SALT`` kept its default value and no target password was stored,
  passhportd generated a random SALT in ``SALT_FILE`` (``passhportd.salt`` next to the database).
  It is part of the backups. With several nodes sharing a database, copy this file on every node.
  If passwords were already stored with the default SALT, passhportd logs a SECURITY warning: set
  a real SALT and enter the target passwords again.

Breaking changes
----------------

=================================== ===========================================================
Change                              Action
=================================== ===========================================================
passhweb refuses to log in when no  Enable LDAP (``[Modules] LDAP = True`` in passhweb.ini, LDAP
authentication is configured (was:  or ``HTACCESSFILE`` in passhportd.ini). Only for a test
everybody superadmin)               setup: ``ANONYMOUS_ADMIN = True`` in passhweb.ini.
passhweb session key: the public    Nothing: a random key is stored in ``SECRET_FILE``
default ``SECRET`` is no longer     (``/home/passhport/var/passhweb.secret``). Users log in
used                                again once.
passhweb cookies are HTTPS only     Serve passhweb over HTTPS (the default with Apache). Plain
                                    HTTP test setups: ``COOKIE_SECURE = False``.
passhweb checks the certificate of  ``PASSHPORTD_HOSTNAME`` must be in the certificate (the
passhportd                          default certificate has ``localhost``); renew an expired
                                    certificate (:doc:`renew-certificate`).
LDAP: STARTTLS before any bind      Servers without STARTTLS: ``LDAP_TLS = ldaps`` (port 636) or,
(``LDAP_TLS = starttls`` by         not recommended, ``none``. ``LDAP_CA_FILE`` checks the
default)                            server certificate.
scp -O and rsync paths: letters,    Paths with spaces or other characters are refused.
digits and ``._@:/~+=,%-`` only
Exit status of scp, sftp, rsync     Scripts that ignored errors may now see them.
and direct commands is the one of
the target; messages on stderr
User names: no quotes,              Only new names and renames are checked.
backslashes, slashes or control
characters
authorized_keys lines start with    Done by the update (``update202612.sh``). Lines added by hand
``restrict,pty,``                   are kept as they are.
passhportd standalone debugger off  ``[Network] DEBUG = True`` to enable it (localhost only).
=================================== ===========================================================

Backup and restore
------------------

``tools/bin/passhport-backup.sh`` (as root) saves in one archive, mode 0600, in
``/var/backups/passhport`` (``-o <dir>`` for another directory):

* the database: SQLite (consistent copy) or PostgreSQL (``pg_dump``, package
  ``postgresql-client``);
* ``/etc/passhport`` (ini files, TOTP key file), the generated SALT file, ``authorized_keys``;
* ``/home/passhport/.ssh`` (keys of the bastion towards the targets), ``/home/passhport/certs``,
  the Apache sites of PaSSHport;
* a manifest: date, code version, database revision.

The archive contains secrets: keep it as carefully as the bastion. A daily backup, e.g. in
``/etc/cron.d/passhport-backup``:

.. code-block:: none

    30 2 * * * root /home/passhport/passhport/tools/bin/passhport-backup.sh >/dev/null && find /var/backups/passhport -name 'passhport-*.tar.gz' -mtime +14 -delete

``tools/bin/passhport-restore.sh [-y] [-c] <archive>`` (as root) saves the current state, stops
Apache, puts the files and the database back, and starts Apache again. ``-c`` also puts the code
back at the version of the backup (``git checkout`` of the saved commit and its requirements):
use it to go back to the version installed before an update. Restoring on a new machine: install
PaSSHport with the same paths first, then restore.

Older versions
--------------

The update needs a database managed by the migrations (table ``alembic_version``).
``update-passhport.sh`` stops with "not managed by the migrations" otherwise. Very old
installations (before 3.0) may be in this case. Back the database up, then mark it at the
revision matching its schema, as passhport:

.. code-block:: none

    cd /home/passhport/passhport/passhportd
    # the access tables have an expires_at column (PaSSHport 3.0): b9f2e6c9d1a3
    # otherwise (2.x): 13746bb16d7b
    ../../passhport-run-env/bin/python -c 'from app import app; from flask_migrate import stamp; \
        app.app_context().push(); stamp(directory="migrations", revision="13746bb16d7b")'

then run the update as above.
