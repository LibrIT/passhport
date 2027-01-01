Open a Windows server
=====================

If your admin gave you access to a Windows server, passhweb shows how to open it, with your own commands ready
to copy: *Guides*, *Open a Windows server*.

In the browser
--------------

On the page of passhweb, button *Connect* next to the server.

With your remote desktop
------------------------

On Windows, in PowerShell:

.. code-block:: none

    ssh passhport@bastion "passh-rdp --windows" | cmd

On Linux, with FreeRDP (package ``freerdp3-x11`` on Debian and Ubuntu):

.. code-block:: none

    sh -c "$(ssh passhport@bastion 'passh-rdp --linux')"

Your SSH key and your second factor are asked as usual. Then choose the server: type a part of its name, and
press Enter. To go straight to it, add its name after ``--windows`` or ``--linux``.

On Windows and Linux, the guide also has a launcher to download: an icon opens the list of your servers.

On macOS, or with another program, this command shows what to type. It works once, for two minutes:

.. code-block:: none

    ssh -t passhport@bastion passh-rdp

Without SSH key, open the bastion with your remote desktop, and log in with your password of passhweb and the
code of your phone.

What happens on the server is recorded.
