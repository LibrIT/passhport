Use passhport-admin from another machine (API tokens)
=====================================================

By default passhportd has **no authentication**: it must only be reachable from the bastion
(``LISTENING_IP = localhost``, Apache ``Require ip 127.0.0.1/8 ::1/128``). Anybody who can reach
an unauthenticated API controls PaSSHport (users, targets, keys).

To use ``passhport-admin`` (or any API client) from a workstation, enable the API tokens. A
superadmin gets a token through its own ssh key, exactly like a connection to a target:

.. code-block:: none

    $ ssh passhport@bastion.example.org passh-api-token
    ppt_0a1b2c3d4e5f_...
    PaSSHport: API token 0a1b2c3d4e5f valid until 2026-12-21 10:00. Revoke it with: ...

No identity provider is needed. Requests from the bastion itself (the ``passhport`` script,
passhweb) work as before, without token.

1. passhportd
-------------

In ``/etc/passhport/passhportd.ini``:

.. code-block:: none

    [API]
    AUTH = token
    TRUSTED_NETWORKS = 127.0.0.0/8, ::1/128
    # Default and maximum lifetime of the tokens, in hours
    TOKEN_HOURS     = 12
    TOKEN_MAX_HOURS = 720

The ``apitoken`` table is created by the database migrations of the update
(:doc:`upgrade`).

A request from outside ``TRUSTED_NETWORKS`` is accepted only with a token that exists, is not
expired and belongs to a user who is **still a superadmin** (``passhport-admin user
toggleadmin``). Removing the superadmin flag or deleting the user disables its tokens at
once. Only a SHA-256 of the token is stored. Accepted and refused calls are logged with the user
name and the client IP.

A token only opens ``/api/v1``. The rest of passhportd (``/internal``: logins, second factor,
recordings, tokens...) is only reachable from the trusted networks: a token can't create, list or
revoke tokens.

``TRUSTED_NETWORKS`` is compared to the TCP client address only; ``X-Forwarded-For`` is ignored.
Never list the address of a reverse proxy there. In HA, list only the bastion nodes themselves.

2. HTTPS with Apache
--------------------

Remote clients check the certificate against the name they connect to: replace the self-signed
certificate generated at installation by one whose subject alternative name is the bastion's
DNS name (company CA, ACME...). Then in ``/etc/apache2/sites-available/passhport.conf``:

.. code-block:: none

    Listen 5000
    <VirtualHost *:5000>
      ServerName bastion.example.org

      SSLEngine               on
      SSLProtocol             -all +TLSv1.2 +TLSv1.3
      SSLCertificateFile      /etc/ssl/passhport/fullchain.pem
      SSLCertificatekeyFile   /etc/ssl/passhport/privkey.pem

      WSGIDaemonProcess passhport user=passhport group=passhport threads=5  python-home=/home/passhport/passhport-run-env/
      WSGIScriptAlias / /home/passhport/passhport/tools/bin/passhportd.wsgi
      # mod_wsgi drops the Authorization header unless told otherwise
      WSGIPassAuthorization On
      <Directory /home/passhport/ >
        WSGIProcessGroup passhport
        WSGIApplicationGroup %{GLOBAL}
        # Only with [API] AUTH = token! Restrict to the admin networks anyway
        Require ip 127.0.0.1/8 ::1/128 192.0.2.0/24
      </Directory>
    </VirtualHost>

Without ``WSGIPassAuthorization On`` every remote call is refused with 401. Keep a network
filter (``Require ip`` or a firewall) to the admin networks: the token is a second barrier, not
a reason to expose the API to the Internet.

The standalone ``passhportd`` (without Apache) also serves HTTPS when ``[SSL] SSL = True``; its
debugger is only enabled with ``[Network] DEBUG = True`` and never on a non-localhost address.

3. passhport-admin on a workstation
-----------------------------------

In ``/etc/passhport/passhport-admin.ini`` (or the ``passhport-admin.ini`` next to the script):

.. code-block:: none

    [SSL]
    SSL            = True
    # CA bundle of the passhportd certificate, or "system"
    SSL_CERTIFICAT = system

    [Network]
    PASSHPORTD_HOSTNAME = bastion.example.org
    PASSHPORTD_PORT = 5000

    [API]
    TOKEN_COMMAND = ssh passhport@bastion.example.org passh-api-token

At the first command, passhport-admin runs ``TOKEN_COMMAND`` (your ssh key, its passphrase if
any), caches the token in ``~/.cache/passhport-admin/token`` (mode 0600) and uses it. When the
token expires or is revoked, it gets a new one automatically. Remove the file to forget it.

``TOKEN_COMMAND`` is any command printing a token, e.g. with another port or key:
``ssh -p 2222 -i ~/.ssh/admin_key passhport@bastion passh-api-token 48`` (48 hours).

``[API] TOKEN_CACHE`` changes the cache file. In cron jobs, use a key without passphrase
and ``ssh -o BatchMode=yes ...`` in ``TOKEN_COMMAND``, or give a token in the
``PASSHPORT_ADMIN_TOKEN`` environment variable.

If the superadmin has a ``totp`` MFA method, ``passh-api-token`` is a non-interactive connection: it
works within ``GRACE_MINUTES`` after a code typed in the interactive menu, from the same address
(see :doc:`mfa`). A ``fido2`` superadmin touches the key, as for any connection.

4. Managing the tokens
----------------------

From any machine with the superadmin's ssh key:

.. code-block:: none

    ssh passhport@bastion passh-api-token          # new token (TOKEN_HOURS)
    ssh passhport@bastion passh-api-token 48       # new token valid 48 hours
    ssh passhport@bastion passh-api-token read     # new token which only reads
    ssh passhport@bastion passh-api-token list     # unexpired tokens (never the secrets)
    ssh passhport@bastion passh-api-token revoke 0a1b2c3d4e5f
    ssh passhport@bastion passh-api-token revoke all

Expired tokens are refused, and deleted at the next ``passh-api-token`` or ``passh-api-token list``.

What it does not protect
------------------------

- Local access to the bastion: processes on the bastion are trusted, as before.
- A stolen token can be used until it expires or is revoked: keep the lifetimes short, and
  revoke the tokens of a lost laptop (``passh-api-token revoke all``).
- A stolen ssh key of a superadmin gives tokens, as it already gives access to the targets.
- passhweb keeps its own authentication (LDAP / htaccess).
