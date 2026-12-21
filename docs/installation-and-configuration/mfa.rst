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
key kept in a separate file. Create it once:

.. code-block:: none

    python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" \
        > /etc/passhport/mfa.key
    chown passhport:passhport /etc/passhport/mfa.key
    chmod 600 /etc/passhport/mfa.key

* Never reuse the ``[Database] SALT``. Back the file up: without it, every TOTP user must enroll
  again.
* With several nodes sharing a database, copy **the same file** on every node, and give every node
  a unique ``NODE_NAME`` (``passhport.ini``).
* Rotation: put a new key on the first line, keep the old one below: new secrets use the first key,
  all of them decrypt.
* A missing or group/world-readable file refuses every TOTP login (fail closed, logged).

**Clocks**: TOTP needs NTP on every node (a ±30 s drift is accepted).

**fido2**: OpenSSH ≥ 8.2 on the bastion for sk-* keys, ≥ 8.4 for the PIN (``verify-required``).
Debian 11 and 12 are fine, RHEL 8 is not.

**sshd**: if you use ``AcceptEnv`` (see :doc:`make-passhport-more-transparent-for-user`), keep it
limited to ``PASSHPORT_TARGET``. No MFA decision uses a client variable, but ``AcceptEnv *`` would
give clients control over the environment of PaSSHport.

2. Settings
-----------

``[MFA]`` section of ``/etc/passhport/passhportd.ini`` (every key is optional):

========================= ======= =================================================================
Key                       Default Role
========================= ======= =================================================================
DEFAULT_MFA_METHOD        none    Method of the users created without one (creation only)
FIDO2_VERIFY_REQUIRED     True    fido2: PIN + touch (False: touch only)
TOTP_KEY_FILE             ...     ``/etc/passhport/mfa.key``
TOTP_MAX_FAILURES         5       Wrong codes before lockout
TOTP_LOCKOUT_MINUTES      15      Lockout duration (0: until an admin unlocks)
TOTP_ENROLL_HOURS         72      Time given to enroll (totp, choice) after the method is set
MFA_SESSION_MAX_HOURS     12      Back to the menu (KEEPCONNECT) without a new code
GRACE_MINUTES             60      scp, rsync, direct commands: see below (0: refused)
========================= ======= =================================================================

Upgrade the database after the update, as for any new version.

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

In passhweb, the usergroup page has a "MFA of the members" box (Preview, Apply). Users with classic
SSH keys are skipped by ``fido2``: give them ``choice``, they will register their security key
themselves.

A typical migration: ``totp`` or ``choice`` for the people, ``none`` for the service accounts that
run unattended scp or rsync.

4. What the users see
---------------------

See :doc:`../user-side-usage/mfa`. In short:

* **totp**: at their next interactive login (``ssh passhport@bastion``), a QR code to scan, then a
  code. Then a code at every interactive login.
* **choice**: a menu: TOTP (as above) or security key. For a security key the user pastes the
  public key generated on their computer; it **replaces all their SSH keys** and they reconnect with
  it. They become ``totp`` or ``fido2``; set ``choice`` again to let them choose again.
* **fido2**: nothing changes in PaSSHport; the SSH client asks for the PIN and a touch.

Only the interactive menu asks for a code. scp, sftp, rsync, ``ssh bastion target command``,
``ssh -t bastion target`` and ``PASSHPORT_TARGET`` are accepted for a ``totp`` user who typed a
code in the menu **from the same address** less than ``GRACE_MINUTES`` ago; otherwise they are
refused with a message on stderr. A ``choice`` or not yet enrolled user must use the menu first.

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
