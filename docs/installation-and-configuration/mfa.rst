Multi-factor authentication (MFA)
=================================

Every PaSSHport user logs in to the same Unix account (``passhport``): their SSH key tells who they
are. MFA is chosen **per user**, by an admin:

============ ============================================================================
Method       Effect
============ ============================================================================
``none``     No second factor (default, nothing changes for existing users)
``totp``     A 6-digit code from a phone application (Google Authenticator, FreeOTP...)
``fido2``    A security key (YubiKey, Windows Hello...): sk-* SSH keys only
``choice``   MFA is mandatory, the user picks ``totp`` or ``fido2`` at their first login
============ ============================================================================

Without any change of configuration, every user stays ``none`` and PaSSHport behaves exactly as
before.

1. Prepare the bastion
----------------------

**TOTP key file** (``totp`` and ``choice``). The TOTP secrets are encrypted in the database with a
key kept in a separate file. Create it once (``update-passhport.sh -k`` does it too):

.. code-block:: none

    python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" \
        > /etc/passhport/mfa.key
    chown passhport:passhport /etc/passhport/mfa.key
    chmod 600 /etc/passhport/mfa.key

* Never reuse the ``[Database] SALT``. Back the file up: without it, every TOTP user must enroll
  again.
* With several nodes sharing a database, copy **the same file** on every node
  (``tools/bin/passhport-sync-secrets.sh <node>...``, see :doc:`upgrade`), and give every node a
  unique ``NODE_NAME`` (``passhport.ini``).
* Rotation: put a new key on the first line, keep the old one below: new secrets use the first key,
  all of them decrypt.
* A missing file, or a file with any group or other permission (only 0600 or 0400 are
  accepted), refuses every TOTP login (fail closed, logged).

**Clocks**: TOTP needs NTP on every node (a ±30 s drift is accepted).

**fido2**: OpenSSH ≥ 8.2 on the bastion for sk-* keys, ≥ 8.4 for the PIN (``verify-required``).
Debian 12 and 13 are fine, RHEL 8 is not.

**sshd**: if you use ``AcceptEnv`` (see :doc:`make-passhport-more-transparent-for-user`), keep it
limited to ``PASSHPORT_TARGET``. No MFA decision uses a client variable, but ``AcceptEnv *`` would
give clients control over the environment of PaSSHport.

2. Settings
-----------

``[MFA]`` section of ``/etc/passhport/passhportd.ini`` (every key is optional):

========================= ======================== ==================================================
Key                       Default                  Role
========================= ======================== ==================================================
DEFAULT_MFA_METHOD        none (*)                 Method of the users created without one
                                                   (creation only): none, choice, totp, fido2
FIDO2_VERIFY_REQUIRED     True                     fido2: PIN + touch (False: touch only)
TOTP_KEY_FILE             /etc/passhport/mfa.key   Fernet key file (see above)
TOTP_ISSUER               PaSSHport                Name shown by the phone application
TOTP_DIGITS               6                        Digits of a code
TOTP_PERIOD               30                       Seconds per code
TOTP_VALID_WINDOW         1                        Accepted drift, in periods (±30 s)
TOTP_MAX_FAILURES         5                        Wrong codes before lockout
TOTP_LOCKOUT_MINUTES      15                       Lockout duration (0: until an admin unlocks)
TOTP_ENROLL_HOURS         72                       Time given to enroll (totp, choice) after the
                                                   method is set (0: no deadline)
MFA_SESSION_MAX_HOURS     12                       Back to the menu (KEEPCONNECT) without a new code
GRACE_MINUTES             60                       scp, rsync, direct commands: see below
                                                   (0: refused)
FIDO2_GRACE_MINUTES       0 (*)                    fido2: classic SSH keys accepted after a login
                                                   with the security key, see below (0: never)
========================= ======================== ==================================================

(*) A new installation sets ``DEFAULT_MFA_METHOD = choice`` and ``FIDO2_GRACE_MINUTES = 60``. An update
never changes the behaviour by itself: it explains each novelty and asks, *no* being the default answer.

The new tables are created by the database migrations of the update (:doc:`upgrade`).

Changing ``FIDO2_VERIFY_REQUIRED`` doesn't rewrite the existing authorized_keys lines: they change
when a user is edited, or all at once with, on the bastion (as passhport):

.. code-block:: none

    /home/passhport/passhport-run-env/bin/python3 \
        /home/passhport/passhport/tools/bin/passhportd-call user/generate/authorized_keys

3. Set the method of the users
------------------------------

One user (``passhport-admin`` or the user page of passhweb, superadmins only):

.. code-block:: none

    passhport-admin user create bob@example.com "ssh-ed25519 AAAA..." --mfa=totp
    passhport-admin user edit bob@example.com --newmfa=choice

Several users at once: every member of a usergroup (and of its subgroups), and/or names. The
changes are shown first, then applied after confirmation:

.. code-block:: none

    passhport-admin user setmfa choice --usergroup=contractors --dry-run
    passhport-admin user setmfa totp --usergroup=contractors alice@example.com

Add ``-f`` to apply without confirmation (scripts). In passhweb, the usergroup page has a "MFA of
the members" box (Preview, Apply). Users without security key are skipped by ``fido2``: give them
``choice``, they will register their security key themselves.

A user can have any number of SSH keys (second computer, spare security key), with the same method
and rules. In passhweb, use the "SSH keys" box of the user page, or:

.. code-block:: none

    passhport-admin user addkey bob@example.com "sk-ssh-ed25519@openssh.com AAAA... bob@spare"
    passhport-admin user listkeys bob@example.com
    passhport-admin user rmkey bob@example.com <hash shown by listkeys>

A typical migration: ``totp`` or ``choice`` for the people, ``none`` for the service accounts that
run unattended scp or rsync.

4. What the users see
---------------------

See :doc:`../user-side-usage/mfa`. In short:

* **totp**: at their next interactive login (``ssh passhport@bastion``), a QR code to scan, then a
  code. Then a code at every interactive login.
* **choice**: a menu: TOTP (as above) or security key. For a security key PaSSHport shows one
  line to paste on their computer (``ssh-keygen ... | ssh passhport@bastion passh-enroll-key``): the new
  key **replaces all their SSH keys** and they reconnect with it. Behind a NAT or in HA, set
  ``SSH_CONFIG_HOSTNAME`` (``passhport.ini``) so that this line has the address the users type. They become ``totp`` or ``fido2``; set ``choice`` again to let them choose again.
* **fido2**: nothing changes in PaSSHport; the SSH client asks for the PIN and a touch.

Only the interactive menu asks for a code. scp, sftp, rsync, ``ssh bastion target command``,
``ssh -t bastion target`` and ``PASSHPORT_TARGET`` are accepted for a ``totp`` user who typed a
code in the menu **from the same address** less than ``GRACE_MINUTES`` ago; otherwise they are
refused with a message on stderr. A ``choice`` or not yet enrolled user must use the menu first.
This also applies to the aliases generated by ``ssh bastion passh-ssh-config`` and to ``passh-api-token``.

**Grace time of the security keys** (optional, ``FIDO2_GRACE_MINUTES``, e.g. 60). A security key is
asked at every connection. The classic SSH keys of a ``fido2`` user are kept, but
disabled. With this option, they work after a login with the security key, from the same address, until
the end of the delay (menu, scp, rsync, direct commands). The rest of the time sshd refuses them,
and the SSH client goes on with the security key by itself.

* The delay starts when the security key is used; the classic key never extends it.
* A user who picks a security key in the ``choice`` menu keeps their old keys: the classic ones are
  disabled. They work again if the user leaves ``fido2``: remove the ones you don't want any more.
* Lost security key: remove it from the user. PaSSHport never does it by itself.
* To add a classic key: ``passhport-admin user addkey bob@example.com "ssh-ed25519 AAAA..."``.
* Behind a shared address (office, VPN), a stolen classic key works during the delay: ask the users
  to protect it with a passphrase. PaSSHport can't check it.
* It needs OpenSSH ≥ 7.7 on the bastion. With several nodes, the delay is opened on the node where
  the security key was used.

**Spare.** An account has one method at a time, and its spare is of the same kind: a second security
key (see above), or a second phone. A ``totp`` user adds the second phone alone, with a code of the
first one: ``ssh -t passhport@bastion passh-add-phone``. Each phone has its own secret. When one is lost,
remove it on the user page of passhweb: the other one keeps working.

5. Lost phone, lockout, departure
---------------------------------

.. code-block:: none

    passhport-admin user mfareset bob@example.com    # only phone lost: new enrollment (new TOTP_ENROLL_HOURS window)
    passhport-admin user mfaunlock bob@example.com   # after too many wrong codes

The same buttons are on the user page of passhweb. Leaving ``totp`` deletes the secret. Enrollment,
lockout, reset and method changes are logged (``MFA <event> user=...``) and notified as configured
in ``[NOTIFICATIONS]``.

6. Second factor of passhweb
----------------------------

A superadmin manages the whole bastion from passhweb: a password alone is not enough to protect it.
In ``/etc/passhport/passhweb.ini``, then ``systemctl restart apache2``:

.. code-block:: none

    [Modules]
    LDAP          = True
    WEB_MFA       = all
    SESSION_HOURS = 8

* ``WEB_MFA``: ``off`` (default after an update), ``superadmins`` or ``all`` (new installation, recommended). With
  ``superadmins``, the other users give their second factor when they need it: terminal, files, replay of
  their sessions.
* ``SESSION_HOURS``: longest session (default: 8, or no limit with ``WEB_MFA = off``).

After the password, passhweb asks for a code:

* ``totp`` user: the code of their phone, the same as for SSH;
* other users: the code given by ``ssh -t passhport@bastion passh-login``, once their SSH key (and their
  security key) is accepted. It works for 2 minutes, only once. During the grace time, the classic key
  of a ``fido2`` user is enough. A ``choice`` user enrolls first.

There is nothing else to register, but every user of passhweb must have an SSH key in PaSSHport, and
reach the SSH port of the bastion (``totp`` users only need it to enroll).

Wrong passwords and codes are limited, whatever ``WEB_MFA``: after 10 failures, the login is refused
for 15 minutes from this address. After ``TOTP_MAX_FAILURES`` wrong TOTP codes, passhweb is closed to
the user for 15 minutes, from every address: somebody has their password. SSH stays open.

7. Don't get locked out
-----------------------

Have at least two superadmins, with two keys each (and two phones for ``totp``). passhweb shows a red
warning to a lone superadmin who has only one key or one phone, and a guide ("Guides", for the superadmins only). A superadmin is named on the
bastion, never from passhweb. The same command takes the right away: read its answer.

.. code-block:: none

    passhport-admin user toggleadmin alice@example.com

Already locked out? As root on the bastion (console of the server or of the hypervisor):

.. code-block:: none

    # lost key: add a new one, then remove the old one
    su - passhport -c 'passhport-admin user addkey alice@example.com "ssh-ed25519 AAAA..."'
    # lost phone: new enrollment
    su - passhport -c 'passhport-admin user mfareset alice@example.com'

If nobody can get a code for passhweb, set ``WEB_MFA = off`` and restart apache2, the time to fix it.

8. Limits
---------

MFA protects against a stolen or copied SSH private key. It does not protect against someone who
already has access to the bastion itself (root, the ``passhport`` account, or the local API, which
can set a user back to ``none``). passhweb still sees the passwords typed: keep it behind a VPN or a
firewall if you can. Keep passhportd on localhost, or use API
tokens (:doc:`api-remote-access`).
