Renew passhportd TLS certificate
===================================

passhportd and the website use a certificate made by the installation. After its end, nobody can
connect any more, SSH included:

.. code-block:: none

  # ssh passhport@passhport.example.com
  No such user in PaSSHport database.
  tip: it can be a SSL certificate misconfiguration.

It lasts 10 years, but only one year if the bastion was installed with 4.6 or before. The update offers
a new one, and the admins get a mail 45 days before the end. As root on the bastion:

.. code-block:: none

  # /home/passhport/passhport/tools/bin/passhport-certificate.sh       its end and its names
  # /home/passhport/passhport/tools/bin/passhport-certificate.sh new   a new one, for 10 years

The key and the names stay the same, the name of the machine is added, and nobody is disconnected. If
another machine checks this certificate (website on another server, other nodes), copy
``/home/passhport/certs/cert.pem`` there.

A certificate given by an authority is never replaced: put the new one in the same files, then
``systemctl reload apache2``.
