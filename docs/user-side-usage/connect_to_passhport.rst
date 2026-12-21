Connect to PaSSHport
=============================

On Windows
------------

You can use Putty to connect to the passhport bastion indicating your private key.


On Linux / \*nix
--------------------

Use your standard SSH client and connect to the bastion as passhport user:

.. code-block:: none

  ssh passhport@bastion.tld
 
Ready-made ssh configuration
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The bastion gives an ssh client configuration with one entry per target you can access:

.. code-block:: none

  ssh passhport@bastion.tld ssh-config > ~/.ssh/passhport_config

Add this line once, at the top of ``~/.ssh/config`` (before any ``Host`` line):

.. code-block:: none

  Include ~/.ssh/passhport_config

Then connect, copy or browse files with the target name (a ``@`` in a target name becomes ``_``):

.. code-block:: none

  ssh targetname
  scp file targetname:/tmp/
  sftp targetname

Run the first command again when your access list changes. It needs OpenSSH 7.8 or later on your
computer (Windows 10 and 11 included), and the administrator must have allowed the
``PASSHPORT_TARGET`` variable (see "Make passhport more transparent for user").

Direct connection without this configuration
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

If you want to be directly connected, you have to specify the target name in the command AND to activate the -t option:

.. code-block:: none

  ssh -t passhport@bastion.tld targetname
  
If you want to launch a command directly, you can use the same syntax adding the command at the end

.. code-block:: none

  ssh -t passhport@bastion.tld targetname 'cat /proc/cpuinfo'
