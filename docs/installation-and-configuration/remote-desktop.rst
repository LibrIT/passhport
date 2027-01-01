Remote desktop (Windows servers)
================================

The remote desktop of your Windows servers can go through PaSSHport, as SSH does: the same users, groups
and accesses, the same second factor, and each session is recorded. The users never know the Windows
password.

.. image:: ../images/remote-desktop.svg
   :alt: The user gets a ticket with SSH, and gives it to the relay, which opens the Windows server and records it

Turn it on
----------

The installation and the update offer it. Later, as root on the bastion:

.. code-block:: none

    /home/passhport/passhport/tools/bin/passhport-rdp.sh on

The first time, it takes a few minutes: FreeRDP, which does the RDP protocol, is downloaded and built. No
access to Internet? The script says which file to copy on the bastion, then ``passhport-rdp.sh on FILE``.
To stop it: ``passhport-rdp.sh off``.

Then **open the port 3389 of the bastion to your users only** (internal network, VPN), never to the whole
Internet. On the Windows servers, only accept the bastion on this port: nobody can go around it.

To have these desktops in the browser too, nothing to install on the computers:

.. code-block:: none

    /home/passhport/passhport/tools/bin/passhport-webssh.sh on

Add a server
------------

In passhweb: *Targets*, *Create*, type *Remote desktop*. Or:

.. code-block:: none

    passhport-admin target create win01 win01.example.org --type=rdp --login='EXAMPLE\bastion'
    passhport-admin target adduser alice@example.org win01

The command asks the password of the Windows account. A script can give it on its standard input, with
``--password``. It is encrypted in the database, and nobody can read it again, not even an admin. Changing
the address or the account of a server forgets its password: it can never be sent elsewhere.

- Use an account made for PaSSHport, allowed to use the remote desktop, whose password doesn't expire.
- With one account for everybody, Windows doesn't know who is there: the page *Sessions* of PaSSHport does.
  By default, Windows also allows only one desktop for each account: the second person takes the place of the
  first one. For several people at once, create several targets with different accounts, or allow several
  sessions for an account in the settings of Windows.
- If a server refuses the account or doesn't answer, its page and the dashboard say it.

How the users connect
---------------------

passhweb shows them how, with their servers: *Guides*, *Open a Windows server*.

- **In the browser**: button *Connect*.
- **With the remote desktop of their computer**: one command, or a launcher to download (a text file, for
  Windows and Linux). Their SSH key and their second factor are asked by SSH, as usual, and not again during the grace
  time (``GRACE_MINUTES``, ``FIDO2_GRACE_MINUTES``, see :doc:`mfa`).
- **Without SSH key**: they open the bastion with their remote desktop, and log in with their password of
  passhweb and the code of their phone.

The first time, their computer asks if it can trust the bastion. To avoid it, give a certificate that your
computers already know (see below).

Sessions
--------

They are in the page *Sessions* with the others. An admin can close one, or watch its video once it is over.
The video is made when the session ends, then the raw recording, much bigger, is deleted. The moments without
any change are cut to 2 seconds.

The screen is recorded, not the keys nor the clipboard: a password typed or pasted in a field which hides it
is not in the video. ``LOG_RETENTION_DAYS`` deletes these recordings like the others. During a long
session, the raw recording can take several GB if the screen moves a lot. With less than 500 MB left in
``/var/log/passhport``, the remote desktops are closed and refused: SSH goes on.

A session is closed at the end of the access or of the account, and outside of the allowed hours. An access
removed during a session closes it within five minutes.

Certificate of a server
-----------------------

PaSSHport remembers the certificate of each server at the first connection, as SSH does, and then refuses
another one: the password is never sent to a server which took its place. You changed it, or installed the
server again? Page of the target, *Settings*, *Accept a new one*, or:

.. code-block:: none

    passhport-admin target forgetcertificate win01

Settings
--------

In ``/etc/passhport/passhportd.ini``, then ``systemctl restart apache2 passhport-rdp`` (it closes the open
desktops):

.. code-block:: none

    [RDP]
    PORT        = 3389
    HOSTNAME    = bastion.example.org
    CLIPBOARD   = True
    CERTIFICATE = /etc/passhport/rdp-cert.pem
    KEY         = /etc/passhport/rdp-key.pem

* ``HOSTNAME``: name that the users type. Empty: the one they use for SSH.
* ``CLIPBOARD``: ``False`` forbids the copies between the computer and the servers. What is copied, text
  or files, is not written in the log.
* ``CERTIFICATE`` and ``KEY``: certificate shown to the computers of the users, with this name. The user
  ``passhport`` must be able to read them. Empty: the certificate of ``[SSL]``.

The name of the bastion, your logo and the message of the login page (``[Login]`` in ``passhweb.ini``) are
also on the screen shown before the desktop. A logo in SVG is not shown there: give a PNG or a JPG.

What it doesn't do
------------------

- No sound, printers nor disks of the computer.
- Farms with a connection broker, and applications without desktop (RemoteApp).
- The remote desktop of Windows (``mstsc``) keeps the size it had when it was opened: open it in full screen,
  or tick *Smart sizing* in the menu of its window. The browser and FreeRDP follow the size of the window.

It doesn't work
---------------

.. code-block:: none

    systemctl status passhport-rdp
    journalctl -u passhport-rdp

Each session is one process: when one stops, the others go on. When the relay itself stops, it starts again
alone, and the open desktops are closed.
