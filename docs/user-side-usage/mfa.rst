Second factor (MFA)
===================

Your admin may ask for a second factor when you connect to PaSSHport.

Code on a phone (TOTP)
----------------------

Install an authenticator application (Google Authenticator, FreeOTP, Microsoft Authenticator...).

**First login**: connect as usual, without command:

.. code-block:: none

    $ ssh passhport@bastion.example.org
    Your account needs a TOTP code (Google Authenticator, FreeOTP, Microsoft Authenticator...).
    Scan this QR code with the application:
    (QR code)
    Or enter this key by hand: JBSWY3DPEHPK3PXP...
    Code shown by the application: 123456
    TOTP enrolled. Your next connections will ask for a code.

**Next logins**: ``MFA code:`` is asked before the list of servers. Back to the list after a
session on a server, no code is asked again.

**scp, rsync, sftp, direct commands** never ask for a code: they work during
the next hour (the delay is set by your admin) after you typed a code in the
menu, from the same computer. Otherwise:

.. code-block:: none

    PaSSHport: MFA required. Log in interactively first (ssh <bastion>, type your code) then retry
    within 60 minutes from the same address.

Log in once (``ssh passhport@bastion``, type the code, leave), then run your copy again.

After 5 wrong codes the account is locked for 15 minutes. Lost phone: ask your admin for a reset,
you will scan a new QR code.

Security key (FIDO2)
--------------------

You need OpenSSH ≥ 8.4 (Linux, Windows 10/11 recent builds; on macOS the OpenSSH of Homebrew) and a
FIDO2 key. Generate a key pair while the security key is plugged in:

.. code-block:: none

    ssh-keygen -t ed25519-sk -O verify-required -f ~/.ssh/id_passhport_sk

Give ``~/.ssh/id_passhport_sk.pub`` to your admin (or paste it when PaSSHport asks, see below).
Then connect with it: the SSH client asks for the PIN and a touch of the key.

.. code-block:: none

    ssh -i ~/.ssh/id_passhport_sk passhport@bastion.example.org

The file ``id_passhport_sk`` is not a secret key: it only points to the security key, which keeps
the secret. Registering a second security key as a spare is a good idea: give its public key to
your admin (``passhport-admin user addkey``).

Your choice
-----------

If your admin lets you choose, the first interactive login shows:

.. code-block:: none

    Your account needs a second factor. Choose one:
      1) a code from a phone application (TOTP)
      2) a security key (FIDO2: YubiKey, Windows Hello...)

* ``1``: TOTP enrollment, as above.
* ``2``: generate the key pair as shown above, paste the content of ``id_passhport_sk.pub``.
  **Your current SSH keys are removed**: reconnect with the security key.
