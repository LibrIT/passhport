Make passhport more transparent for user
========================================

It is possible to configure passhport in a way that it is pretty transparent for users.

First you need to allow passing a the environment variable PASSHPORT_TARGET to sshd:

.. code-block:: none

  echo "AcceptEnv PASSHPORT_TARGET" >> /etc/ssh/sshd_config
  systemctl restart ssh

Only accept this variable: never ``AcceptEnv *`` nor other variables, they would be given to
PaSSHport by any client. PASSHPORT_TARGET only selects a target among the authorized ones: it
never takes part in an access or MFA decision (see :doc:`mfa`).

Users can then get their configuration from the bastion, one ``Host`` per target they can
access:

.. code-block:: none

  ssh passhport@mybastion passh-ssh-config > ~/.ssh/passhport_config
  # once, at the top of ~/.ssh/config:
  Include ~/.ssh/passhport_config

(Windows PowerShell: see :doc:`../user-side-usage/connect_to_passhport`.)

The bastion name and port written in this configuration are the FQDN of the node and 22. Set
the name users actually reach (e.g. the virtual IP name in HA) in ``/etc/passhport/passhport.ini``:

.. code-block:: none

  [MISC]
  SSH_CONFIG_HOSTNAME = mybastion.example.com
  SSH_CONFIG_PORT     = 22


Or setup a ssh client by hand like this :

.. code-block:: none

  Host myhost
    User passhport
    Hostname mybastion
    SetEnv PASSHPORT_TARGET=myhost
    SendEnv PASSHPORT_TARGET

And then use ssh normally

  ssh myhost

or in a command line (e.g for automation tools)

.. code-block:: none

  PASSHPORT_TARGET=myhost ssh -o "SendEnv PASSHPORT_TARGET" passhport@mybastion

