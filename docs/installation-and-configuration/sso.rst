Login with a SSO
================

The website of PaSSHport can use the SSO of your company: Keycloak, or any other one which speaks
OpenID Connect. SSH doesn't change, and works even if the SSO is down.

Switch it on
------------

On the bastion, as root:

.. code-block:: none

  # /home/passhport/passhport/tools/bin/passhport-sso.sh on

The command asks the address of your SSO and the client to use, and gives the redirect address to
declare there. With Keycloak: *Clients*, *Create client*, *OpenID Connect*, *Client authentication: On*.
It checks each answer, then gives you a link, to try it alone in your browser. You see what the SSO
answers and which user of PaSSHport it is. Nothing changes for the others until you say yes.

With several nodes, run it on each one.

Who can log in
--------------

- **The users of PaSSHport.** The SSO says who it is, nothing else: it creates no account and gives no
  right. The first login links the user to their account of the SSO. If this account is created again,
  a superadmin clicks on "Unlink" in the page of the user, tab *Keys and MFA*.
  The name must be one that the users can't change themselves in the SSO.
- **Without the SSO**, on ``https://<bastion>/nosso``: the local accounts, and the users with "Log in
  without the SSO" in their page. Keep one superadmin there: the command asks for it.

The second factor
-----------------

PaSSHport accepts the one of the SSO only if the SSO proves it at each login (``amr`` with ``otp``,
``mfa``, ``hwk``..., or the values of ``acr`` that you give to the command). Else it asks its own after
the SSO. Keycloak doesn't send it by default. To have it:

1. In your login flow (*Authentication*), set the *Authenticator Reference* of the step which asks the
   code to ``otp``, or to ``hwk`` for a security key.
2. In the client, tab *Client scopes*, add to its dedicated scope the mapper *Authentication Method
   Reference (AMR)*.

To open a server in the browser, the SSO asks to log in again when the login is older than
``GRACE_MINUTES``.

When somebody leaves
--------------------

Somebody blocked in the SSO can't log in to the website any more. A page already open works until
``SESSION_HOURS``, and **their SSH keys still work**. With ``LDAP_CHECK = True`` in
``passhportd.ini``, PaSSHport looks at your LDAP twice an hour: who is not there any more, or is
disabled there, loses every access, and their open sessions are closed. If it is the last superadmin,
``passhport-admin user edit <name> --newlocal=yes`` on the bastion keeps them. Without LDAP, deactivate them in
PaSSHport too: give an end to their account.

The SSO is down
---------------

.. code-block:: none

  # /home/passhport/passhport/tools/bin/passhport-sso.sh off

Everybody logs in again with their name and password. ``on`` proposes the same settings.
