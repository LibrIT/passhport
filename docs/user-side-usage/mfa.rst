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
FIDO2 key.

**Your admin lets you choose** (see `Your choice`_ below): insert the security key into your computer,
then paste this line in PowerShell (Windows, not ``cmd``) or a terminal (Linux, macOS). PaSSHport shows it with
the right address:

.. code-block:: none

    ssh-keygen -t ed25519-sk -O verify-required; cat ~/.ssh/id_ed25519_sk.pub | ssh passhport@bastion.example.org passh-enroll-key

Follow what your computer displays (keep the file it proposes). The first part creates the key pair, the second one registers it, using your current SSH key one last time.
Add your usual options (``-i``, ``-p``...) after ``| ssh``.

**Otherwise**, run the first part only (``ssh-keygen -t ed25519-sk -O verify-required``) and give the
content of ``~/.ssh/id_ed25519_sk.pub`` to your admin.

Then connect as usual, without ``-i``: the SSH client asks for the PIN and a touch of the key.

.. code-block:: none

    ssh passhport@bastion.example.org

If ``id_ed25519_sk`` already exists, it is kept and registered. It must have been created with
``verify-required``, otherwise the bastion refuses it: ask your admin to set ``choice`` again and
create another one.

The file ``id_ed25519_sk`` is not a secret key: it only points to the security key, which keeps
the secret. Registering a second security key as a spare is a good idea: give its public key to
your admin, who adds it to your account. Then connect with ``ssh -i <file of this key>``.

Your choice
-----------

If your admin lets you choose, the first interactive login shows:

.. code-block:: none

    Your account needs a second factor. Choose one (to do only once):
      1) my phone: an application gives a code to type at each login
      2) my security key (YubiKey...): a PIN and a touch at each login

* ``1``: TOTP enrollment, as above.
* ``2``: PaSSHport shows the line above and closes the connection: paste the line in the same window.
  **Your current SSH keys are disabled**: reconnect with the security key. If your admin set a grace
  time, they work for this delay after a login with the security key, from the same address.

A second phone
--------------

Add a second phone, in case you lose the first one. Type a code of the first phone, then scan the new
QR code with the second one:

.. code-block:: none

    ssh -t passhport@bastion passh-add-phone

A lost phone? Ask your admin to remove it: the other one keeps working.

Log in to passhweb
------------------

If your admin asks for it, passhweb wants a code after your password. With a phone, type its code, the
same as for SSH. Otherwise paste the command shown by passhweb, and type the code it gives you:

.. code-block:: none

    ssh -t passhport@bastion passh-login

The code works for 2 minutes, only once.
