scp through PaSSHport
=============================

Using CLI
------------

**Linux**

To use SCP throug PaSSHport, use one of the following syntax :

From target to local : 

.. code-block:: none

   $ scp -O passhport@my-passhport-server:TARGET_NAME//etc/fstab /tmp/.


From local to target : 

.. code-block:: none

   $ scp -O /etc/passwd passhport@my-passhport-server:TARGET_NAME//tmp/.

NB : the *-O* option forces scp to use the legacy *SCP* protocol, instead of *sftp* (the default
since OpenSSH 9.0). Paths may only contain letters, digits and ``._@:/~+=,%-``.

**Without -O (sftp protocol), sftp and sshfs**

Give the target with the ``PASSHPORT_TARGET`` variable (the administrator must allow it with
``AcceptEnv PASSHPORT_TARGET`` in sshd_config), and use plain paths:

.. code-block:: none

   $ scp -o SetEnv=PASSHPORT_TARGET=TARGET_NAME /etc/passwd passhport@my-passhport-server:/tmp/.
   $ scp -o SetEnv=PASSHPORT_TARGET=TARGET_NAME passhport@my-passhport-server:/etc/fstab /tmp/.
   $ sftp -o SetEnv=PASSHPORT_TARGET=TARGET_NAME passhport@my-passhport-server

It can be set once in ``~/.ssh/config``:

.. code-block:: none

   Host TARGET_NAME-via-bastion
       HostName my-passhport-server
       User passhport
       SetEnv PASSHPORT_TARGET=TARGET_NAME

   $ scp file TARGET_NAME-via-bastion:/tmp/.

If you can access only one target, ``PASSHPORT_TARGET`` is optional.

**rsync**

.. code-block:: none

   $ rsync -av dir/ passhport@my-passhport-server:TARGET_NAME//tmp/dir/
   $ rsync -av passhport@my-passhport-server:TARGET_NAME//etc/hosts /tmp/.
   $ rsync -av -e "ssh -o SetEnv=PASSHPORT_TARGET=TARGET_NAME" dir/ passhport@my-passhport-server:/tmp/dir/

The exit status of scp, sftp and rsync is the one of the transfer on the target.


**Windows**

For Windows, you have to consider using "pscp" command. You can find it here: https://www.chiark.greenend.org.uk/~sgtatham/putty/latest.html
Be aware that you will need a private key file in "ppk" format. You can use puttygen to generate one or convert your current private key.
Pscp command tries to use SFTP protocol leading to this error: 

.. code-block:: none

   FATAL ERROR: Received unexpected end-of-file from server


In order to use pscp with PaSSHport, consider using this syntax including "-scp" flag:

.. code-block:: none

   pscp -scp -i "C:\path\to\sshkeys\my_private_key.ppk"  "C:\path\to\file\totransfer.txt" passhport@my-passhport-server:TARGET_NAME//pah/to/copy

