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
4.0 and later                 `Update`_: one command
3.0.x                         `From 3.0`_: get the new update script once
older than 3.0                see `Older versions`_ first
============================= =============================================================

Updates from PaSSHport 3.0.0, with SQLite and PostgreSQL databases, are tested: update,
restore of the previous version, update again.

Before the update
-----------------

1. Read `Breaking changes`_ below: some of them need an action (passhweb login, LDAP).
2. Plan a short maintenance window: passhportd and passhweb are restarted, the SSH connections
   opened during the restart may be refused.

Update
------

As root:

.. code-block:: none

    bash /home/passhport/passhport/tools/bin/update-passhport.sh

or, if you prefer to update the code yourself:

.. code-block:: none

    su passhport -c "git -C /home/passhport/passhport pull"
    bash /home/passhport/passhport/tools/updates_scripts/update-latest.sh

Options of ``update-passhport.sh``: ``-r <branch or tag>`` installs another version (without it,
the current branch is followed, fast-forward only), ``-y`` asks no question, ``-n`` skips the
backup (not recommended), ``-k`` creates the TOTP key file of the MFA (see :doc:`mfa`).
``update-latest.sh`` takes ``-y``, ``-n`` and ``-k``.

From 3.0
^^^^^^^^

The update script of 3.0 doesn't know the new steps (it would skip the backup, the new Python
packages and the configuration). Get the one of the new version, then run it:

.. code-block:: none

    su passhport -c "git -C /home/passhport/passhport fetch --tags origin"
    su passhport -c "git -C /home/passhport/passhport show origin/master:tools/bin/update-passhport.sh" > /tmp/update-passhport.sh
    bash /tmp/update-passhport.sh -r master

(``-r <tag>`` for a release). The next updates use the one-line command above.

What the update does
^^^^^^^^^^^^^^^^^^^^

1. **Checks** the installation: no local change in the code, a database managed by the
   migrations.
2. **Backs up** the database, the configuration and the keys (``passhport-backup.sh``, below).
3. Installs the new code (``update-passhport.sh`` only), then runs ``update-latest.sh`` of the new
   code, which:
4. installs the Python requirements (``requirements.txt``);
5. upgrades the database (migrations);
6. runs every version script of ``tools/updates_scripts`` (``update<YYYYMM>.sh``), in order: each
   one can run several times. ``update202612.sh`` adds ``restrict,pty`` in front of the PaSSHport
   lines of ``authorized_keys`` (no port, agent or X11 forwarding);
7. restarts Apache and checks that passhportd answers;
8. **configures the new features**, one question each, with its impact: a passhweb login
   (htaccess) when none is configured, ``DisableForwarding`` for the passhport account in sshd,
   the TOTP key file, MFA for the users who have none. Nothing is changed without a "yes";
   with ``-y`` (or without a terminal) nothing is changed;
9. **checks** the certificate of passhportd, the LDAP connection (STARTTLS), HTTPS for passhweb,
   the SALT, the clock (NTP), the crons still using ``wget``, the new settings;
10. prints a **summary**: what was done, what is left **to do** (with the commands), what is
    **recommended**.

If a step fails before the restart, the script stops and prints the command that puts the
previous version back (``passhport-restore.sh -c``).

Manual update
^^^^^^^^^^^^^

The same steps by hand, as root:

.. code-block:: none

    su passhport -c "git -C /home/passhport/passhport fetch origin"
    su passhport -c "git -C /home/passhport/passhport show origin/master:tools/bin/passhport-backup.sh" > /tmp/passhport-backup.sh
    bash /tmp/passhport-backup.sh
    su - passhport -c "cd passhport && git checkout master && git merge --ff-only"
    su - passhport -c "passhport-run-env/bin/pip install -r passhport/requirements.txt"
    su - passhport -c "cd passhport/passhportd && ../../passhport-run-env/bin/python -c \
        'from app import app; from flask_migrate import upgrade; app.app_context().push(); upgrade(directory=\"migrations\")'"
    bash /home/passhport/passhport/tools/updates_scripts/update202612.sh
    systemctl restart apache2

Always install the requirements and run the migrations **before** restarting Apache: until
then, passhportd runs the previous code. Then go through `Breaking changes`_.

Breaking changes
----------------

Changes from 3.0 that can break something, what they imply, and what to do.

**passhweb refuses every login when no authentication is configured.**
  *Impact:* before, anybody reaching passhweb was superadmin without a password. After the
  update, nobody can log in to passhweb until LDAP or an htaccess file is configured. The SSH
  bastion is not affected.

  *Action:* the update offers to create an htaccess login. Otherwise see
  :doc:`installation-on-debian` ("Web interface login"): ``[Modules] LDAP = True`` in
  passhweb.ini, with LDAP or ``HTACCESSFILE`` in passhportd.ini. Test setups only:
  ``ANONYMOUS_ADMIN = True``.

**passhweb sessions: new session key, HTTPS-only cookies, CSRF token.**
  *Impact:* everybody is logged out once. Over plain HTTP the login no longer holds (the cookie
  is not sent back). Scripts that posted to passhweb forms get 400 (passhweb's own pages are not
  affected).

  *Action:* serve passhweb over HTTPS, as the default Apache setup does. Plain HTTP test setups:
  ``COOKIE_SECURE = False``.

**passhweb checks the certificate of passhportd.**
  *Impact:* if the certificate is expired or doesn't name ``PASSHPORTD_HOSTNAME``, every passhweb
  page fails.

  *Action:* the default certificate names ``localhost``; renew it otherwise
  (:doc:`renew-certificate`). The update checks it.

**LDAP: STARTTLS before any bind** (``LDAP_TLS = starttls`` by default).
  *Impact:* LDAP logins to passhweb fail with a server that has no STARTTLS.

  *Action:* ``LDAP_TLS = ldaps`` (port 636) or, not recommended, ``none``. ``LDAP_CA_FILE`` checks
  the server certificate. The update tests the connection.

**scp -O and rsync paths: letters, digits and** ``._@:/~+=,%-`` **only.**
  *Impact:* copying through the bastion a file whose path has spaces, quotes, accents or shell
  characters is refused (these characters allowed commands to be run on the bastion).

  *Action:* rename, or use scp without ``-O`` (sftp), which has no such limit.

**Exit status of scp, sftp, rsync and direct commands is the one of the target, messages on stderr.**
  *Impact:* scripts, crons and CI jobs that check ``$?`` now see the real failures: a job that
  "succeeded" while its copy or command failed now fails. Scripts reading stdout no longer get
  PaSSHport messages mixed with the output of the command.

  *Action:* check the scripts that run commands through the bastion.

**User names: no quotes, backslashes, slashes, spaces or control characters.**
  *Impact:* creating or renaming such a user is refused (passhport-admin, passhweb). Existing
  users keep working.

  *Action:* none.

**authorized_keys lines start with** ``restrict,pty,``.
  *Impact:* ``ssh -L``, ``-R``, ``-D``, ``-W``, agent and X11 forwarding through the passhport
  account stop working: no more tunnels, and ``ssh -J passhport@bastion`` (ProxyJump) no longer
  works. These connections were never recorded by PaSSHport.

  *Action:* done by the update (``update202612.sh``); lines added by hand are kept as they are.
  Users who used tunnels must go through targets.

**passhportd standalone debugger off.**
  *Impact:* only for passhportd run by hand (development).

  *Action:* ``[Network] DEBUG = True`` to enable it (localhost only).

Backup and restore
------------------

``tools/bin/passhport-backup.sh`` (as root) saves in one archive, mode 0600, in
``/var/backups/passhport`` (``-o <dir>`` for another directory):

* the database: SQLite (consistent copy) or PostgreSQL (``pg_dump``, package
  ``postgresql-client``);
* ``/etc/passhport``: ini files, so a ``[Database] SALT`` set in passhportd.ini, the TOTP key
  file, the htaccess file;
* every file named by the configuration, wherever it is: the generated SALT file
  (``SALT_FILE``), the TOTP key file, ``authorized_keys``, the htaccess file, the LDAP CA file,
  the certificates and keys, the passhweb session key;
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

SALT
^^^^

The SALT encrypts the stored target passwords. Three cases:

* ``[Database] SALT`` set in passhportd.ini: it is used, and saved with the ini files.
* ``SALT`` kept its default value and no target password was stored: passhportd generated a
  random SALT in ``SALT_FILE`` (``passhportd.salt`` next to the database), saved by the backup.
* passwords were already stored with the default SALT: passhportd logs a SECURITY warning. Set a
  real SALT and enter the target passwords again.

Several nodes
^^^^^^^^^^^^^

Nodes sharing a database need the same SALT and the same TOTP key file (and, behind a load
balancer, the same htaccess file and passhweb session key). From the reference node, as root,
with root SSH access to the others:

.. code-block:: none

    /home/passhport/passhport/tools/bin/passhport-sync-secrets.sh -n node2 node3   # compare
    /home/passhport/passhport/tools/bin/passhport-sync-secrets.sh node2 node3      # copy

A ``SALT`` set in passhportd.ini is compared, never copied. A file that is different on a node is
not overwritten without ``-f``: only one of them decrypts the stored passwords and TOTP secrets
of the shared database. Apache is restarted on the nodes that received a file (``-R`` not to).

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
