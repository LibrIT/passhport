Toogle group administrator (PaSSHweb)
=====================================

Explanation
-----------

If you use passhweb, you might want to delegate the right of adding users to someone, like an admin role.
To do so, toggle the admin role of a specific user with passhport-admin:

.. code-block:: none

  $ passhport-admin user toggleadmin username
  This user is now: administrator
  $ passhport-admin user toggleadmin username
  This user is now: NOT administrator

Replace "username" with the user you want to assign the admin role to. The same call through
the API, on the bastion: ``passhportd-call user/togglesuperadmin/username`` (in
``/home/passhport/passhport/tools/bin``, run with the python of the PaSSHport venv).
