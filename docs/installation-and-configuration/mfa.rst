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
DEFAULT_MFA_METHOD        none                     Method of the users created without one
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
FIDO2_GRACE_MINUTES       0                        fido2: classic SSH keys accepted after a login
                                                   with the security key, see below (0: never)
========================= ======================== ==================================================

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
the members" box (Preview, Apply). Users whose primary key is a classic SSH key are skipped by ``fido2``: give them
``choice``, they will register their security key themselves.

A spare security key (or a second computer) is an additional key of the user, with the same
method and rules. There is no limit on their number. In
passhweb, use the "Additional SSH keys" box of the user page, or:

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
  line to paste on their computer (``ssh-keygen ... | ssh passhport@bastion enroll-key``): the new
  key **replaces all their SSH keys** and they reconnect with it. Behind a NAT or in HA, set
  ``SSH_CONFIG_HOSTNAME`` (``passhport.ini``) so that this line has the address the users type. They become ``totp`` or ``fido2``; set ``choice`` again to let them choose again.
* **fido2**: nothing changes in PaSSHport; the SSH client asks for the PIN and a touch.

Only the interactive menu asks for a code. scp, sftp, rsync, ``ssh bastion target command``,
``ssh -t bastion target`` and ``PASSHPORT_TARGET`` are accepted for a ``totp`` user who typed a
code in the menu **from the same address** less than ``GRACE_MINUTES`` ago; otherwise they are
refused with a message on stderr. A ``choice`` or not yet enrolled user must use the menu first.
This also applies to the aliases generated by ``ssh bastion ssh-config`` and to ``api-token``.

**Grace time of the security keys** (optional, ``FIDO2_GRACE_MINUTES``, e.g. 60). A security key is
asked at every connection. The classic SSH keys of a ``fido2`` user (additional keys) are kept, but
disabled. With this option, they work after a login with the security key, from the same address, until
the end of the delay (menu, scp, rsync, direct commands). The rest of the time sshd refuses them,
and the SSH client goes on with the security key by itself.

* The delay starts when the security key is used; the classic key never extends it.
* A user who picks a security key in the ``choice`` menu keeps their old classic keys, disabled.
  They work again if the user leaves ``fido2``: remove the ones you don't want any more. Only a
  primary key which is already a security key is replaced (lost key).
* To add a classic key: ``passhport-admin user addkey bob@example.com "ssh-ed25519 AAAA..."``.
* Behind a shared address (office, VPN), a stolen classic key works during the delay: ask the users
  to protect it with a passphrase. PaSSHport can't check it.
* It needs OpenSSH ≥ 7.7 on the bastion. With several nodes, the delay is opened on the node where
  the security key was used.

5. Lost phone, lockout, departure
---------------------------------

.. code-block:: none

    passhport-admin user mfareset bob@example.com    # new enrollment (new TOTP_ENROLL_HOURS window)
    passhport-admin user mfaunlock bob@example.com   # after too many wrong codes

The same buttons are on the user page of passhweb. Leaving ``totp`` deletes the secret. Enrollment,
lockout, reset and method changes are logged (``MFA <event> user=...``) and notified as configured
in ``[NOTIFICATIONS]``.

6. Limits
---------

MFA protects against a stolen or copied SSH private key. It does not protect against someone who
already has access to the bastion itself (root, the ``passhport`` account, or the local API, which
can set a user back to ``none``), nor the passhweb login. Keep passhportd on localhost, or use API
tokens (:doc:`api-remote-access`).
