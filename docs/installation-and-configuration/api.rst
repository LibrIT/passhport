REST API
========

Manage the users, the servers, the groups and the accesses from your scripts.

One word for each action
------------------------

.. list-table::
   :header-rows: 1

   * - You want to
     - Word
     - Example
   * - Read
     - ``GET``
     - ``GET /users``: list the users
   * - **Create**
     - ``POST``
     - ``POST /users``: create a user
   * - Change
     - ``PATCH``
     - ``PATCH /users/alice``: change alice
   * - Give an access, add to a group
     - ``PUT``
     - ``PUT /targets/web01/users/alice``: alice can reach web01
   * - Delete, remove
     - ``DELETE``
     - ``DELETE /users/alice``: delete alice

It is the same for the servers (``/targets``), the groups of users (``/usergroups``) and the groups of
servers (``/targetgroups``).

Before you start
----------------

:doc:`Open the API to your machine <api-remote-access>`, then copy these lines in your terminal. The next examples
use them:

.. code-block:: bash

    BASTION=bastion.example.org
    TOKEN=$(ssh passhport@$BASTION passh-api-token)

    api() {
        curl -sS -X "$1" "https://$BASTION:5000/api/v1$2" \
             -H "Authorization: Bearer $TOKEN" \
             -H "Content-Type: application/json" ${3:+-d "$3"}
    }

.. warning::

   This token has **all the rights of a superadmin** for 12 hours. To read only, ask for
   ``passh-api-token read``: it can't change anything, but it reads everything (commands included), except the passwords.

The former addresses (``/user/list``, ``/target/create``...) don't exist any more since the version 4.5.
``/internal`` is only for PaSSHport itself: it can change at any time.

Users
-----

Create a user
~~~~~~~~~~~~~

.. code-block:: api

    api POST /users '{"name": "alice", "ssh_key": "ssh-ed25519 AAAAC3Nz... alice@laptop"}'

The answer is the new user:

.. code-block:: json

    {
      "name": "alice",
      "comment": "",
      "created": "2027-01-01T10:12:00",
      "superadmin": false,
      "mfa_method": "none",
      "mfa_state": null,
      "locked": false,
      "log_size_mb": null,
      "manager_of": [],
      "ssh_keys": [
        {
          "id": "dGygXlQR...",
          "type": "ssh-ed25519",
          "ssh_key": "ssh-ed25519 AAAAC3Nz... alice@laptop",
          "comment": "alice@laptop",
          "added": "2026-12-27T18:27:04",
          "added_before": null,
          "old": false
        }
      ],
      "phones": [],
      "browser_keys": [],
      "local": false,
      "password_set": null,
      "ends": null,
      "ended": false,
      "login_hours": null,
      "closed": null,
      "deactivated": null,
      "deactivated_why": null,
      "in_directory": null,
      "no_sso": false,
      "sso": false
    }

You can also give ``comment``, ``superadmin`` (``true`` or ``false``), ``mfa_method`` (``none``,
``choice``, ``totp`` or ``fido2``) and ``log_size_mb`` (biggest recording of a session, ``0``: no limit,
``null``: the one of ``passhportd.ini``). For somebody who only uses passhweb, replace ``ssh_key`` by
``"web_only": true``: ``mfa_method`` is then ``choice`` (phone or security key, as they want), ``totp``
(phone only) or ``fido2`` (security key only).

Local accounts, end and hours
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

For somebody who is not in the LDAP, ``local`` keeps the password of passhweb in PaSSHport. A name which
is in the LDAP is refused. ``ends`` closes the account at this date, ``login_hours`` says when the user can
connect, always in the time of the bastion. ``null`` removes them. What is open is closed at the end. A
superadmin can't have an end nor hours.

.. code-block:: api

    api PATCH /users/alice '{"local": true, "ends": "2027-03-31T18:00", "login_hours": "mon-fri 08:00-19:00, sat 09:00-12:00"}'
    api PATCH /users/alice '{"ends": null, "login_hours": null}'

When the LDAP is checked (``LDAP_CHECK``), ``deactivated`` is the date when a user who left lost their
accesses, and ``deactivated_why`` the reason. ``local: true`` keeps them with a password of PaSSHport,
``deactivated: false`` opens their accesses again. With a SSO, ``no_sso: true`` lets a user log in without
it, and ``sso: false`` forgets their account of the SSO:

.. code-block:: api

    api PATCH /users/alice '{"deactivated": false}'

The code for the first login, to give to the user: they type it as password, then choose theirs. Ask for a
new one if the password is lost, the former one is refused at once:

.. code-block:: api

    api POST /users/alice/code

.. code-block:: json

    {"code": "K7QM-2XRD", "hours": 72}

Read the users
~~~~~~~~~~~~~~

.. code-block:: api

    api GET /users
    api GET /users/alice

``?search=ali`` finds a part of the name, here and in every list. ``?names=true`` only gives the names:

.. code-block:: api

    api GET /users?search=ali

Every server alice can reach now, through her groups too:

.. code-block:: api

    api GET /users/alice/access

.. code-block:: json

    {"items": [{"target": "web01", "type": "ssh", "hostname": "web01.example.org",
                "expires": "2027-03-31T00:00:00",
                "through": [{"usergroup": "developers", "targetgroup": null}]}]}

Everybody who can reach a server now, with the same details:

.. code-block:: api

    api GET /targets/web01/access

What the members of a group can reach:

.. code-block:: api

    api GET /usergroups/developers/access

Change a user
~~~~~~~~~~~~~

Only give what changes:

.. code-block:: api

    api PATCH /users/alice '{"comment": "Developer", "superadmin": true}'

``ssh_key`` replaces her key. ``name`` renames the user: her address changes too.

.. code-block:: api

    api PATCH /users/alice '{"name": "alice.martin"}'
    api GET /users/alice.martin

Delete a user
~~~~~~~~~~~~~

Her keys and her accesses are removed. Her connections stay in the log. ``dry_run`` only tells what she
is attached to, also for the servers and the groups:

.. code-block:: api

    api DELETE /users/alice?dry_run=true
    api DELETE /users/alice

SSH keys of a user
~~~~~~~~~~~~~~~~~~

Add a second key, list the keys, remove one with its ``id``:

.. code-block:: api

    api POST /users/alice/keys '{"ssh_key": "ssh-ed25519 AAAAC3Nz... alice@home", "comment": "home"}'
    api GET /users/alice/keys
    api DELETE /users/alice/keys/dGygXlQR...

The last key is refused, except with ``?web_only=true``: she will only use passhweb.

Second factor
~~~~~~~~~~~~~

Alice has a new phone, she enrolls again at her next login:

.. code-block:: api

    api DELETE /users/alice/mfa

She lost one of her two phones, or the security key she uses in passhweb (see ``phones`` and
``browser_keys``):

.. code-block:: api

    api DELETE /users/alice/phones/spare
    api DELETE /users/alice/browser_keys/1

She is locked after too many wrong codes:

.. code-block:: api

    api DELETE /users/alice/lock

Several users at once: the members of a group, with the groups inside, or a list of ``names``. With
``dry_run``, the answer says what would change, and nothing is written:

.. code-block:: api

    api PATCH /users '{"mfa_method": "totp", "names": ["alice"], "dry_run": true}'
    api PATCH /users '{"mfa_method": "totp", "usergroup": "developers"}'

Servers
-------

Create a server
~~~~~~~~~~~~~~~

.. code-block:: api

    api POST /targets '{"name": "web01", "hostname": "web01.example.org"}'

You can also give ``login`` (``root`` without it), ``port``, ``type`` (``ssh``, ``rdp``, ``postgresql``,
``mysql`` or ``oracle``), ``comment``, ``ssh_options``, ``session_hours``, ``change_key`` and
``change_password``.

A Windows server, with the account that PaSSHport uses to open it:

.. code-block:: api

    api POST /targets '{"name": "win01", "hostname": "win01.example.org", "type": "rdp", "login": "EXAMPLE\\bastion", "password": "its password"}'

The password is never given back: ``password_set`` says if there is one. It is forgotten if you change
the ``hostname``, the ``port`` or the ``login`` without giving it again.

Read, change, delete
~~~~~~~~~~~~~~~~~~~~

.. code-block:: api

    api GET /targets
    api GET /targets/web01
    api PATCH /targets/web01 '{"port": 2222}'
    api DELETE /targets/web01

Does the connection work?
~~~~~~~~~~~~~~~~~~~~~~~~~

The bastion opens a real SSH connection to the server:

.. code-block:: api

    api POST /targets/web01/check

.. code-block:: json

    {"name": "web01", "ok": true, "code": 0, "command": "ssh -p22 ..."}

New certificate of a Windows server
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

PaSSHport remembers the certificate of the first connection, and then refuses another one. If you have
changed it, forget the old one:

.. code-block:: api

    api DELETE /targets/win01/certificate

Passwords of root
~~~~~~~~~~~~~~~~~

Only for a server with ``change_password``, the most recent first. A token which only reads can't see them:

.. code-block:: api

    api GET /targets/web01/passwords

Accesses
--------

Give an access
~~~~~~~~~~~~~~

To a user, or to a group of users:

.. code-block:: api

    api PUT /targets/web01/users/alice
    api PUT /targets/web01/usergroups/developers

Until a date, in the time of the bastion. ``null`` removes the date:

.. code-block:: api

    api PUT /targets/web01/users/alice '{"expires": "2027-03-31T18:00"}'
    api PUT /targets/web01/users/alice '{"expires": null}'

Who has an access?
~~~~~~~~~~~~~~~~~~

.. code-block:: api

    api GET /targets/web01/users
    api GET /targets/web01/usergroups

Remove an access
~~~~~~~~~~~~~~~~

.. code-block:: api

    api DELETE /targets/web01/users/alice

Groups
------

A group of users:

.. code-block:: api

    api POST /usergroups '{"name": "developers", "comment": "Web team"}'
    api PUT /usergroups/developers/users/alice
    api GET /usergroups/developers/users
    api DELETE /usergroups/developers/users/alice

``?all=true`` adds the members of the groups inside. The groups of a user, or of a server:

.. code-block:: api

    api GET /usergroups/developers/users?all=true
    api GET /users/alice/memberof
    api GET /targets/web01/memberof

``managers`` instead of ``users``: who can manage this group in passhweb.

A group of servers, opened to a group of users:

.. code-block:: api

    api POST /targetgroups '{"name": "production"}'
    api PUT /targetgroups/production/targets/web01
    api PUT /targetgroups/production/usergroups/developers '{"expires": "2027-03-31"}'

A group can also be put in another one: ``PUT /usergroups/developers/usergroups/interns``. The groups are
listed, changed and deleted as the users:

.. code-block:: api

    api GET /usergroups
    api GET /usergroups/developers
    api PATCH /usergroups/developers '{"comment": "Web and mobile"}'
    api DELETE /usergroups/developers

Connections
-----------

The most recent first, 50 by page:

.. code-block:: api

    api GET /connections
    api GET '/connections?user=alice&from=2026-12-01&to=2026-12-31'
    api GET '/connections?target=web01&open=true&page=1'

.. code-block:: json

    {
      "page": 1,
      "more": false,
      "items": [
        {"id": 42, "user": "alice", "target": "web01", "start": "2026-12-27T10:15:00", "end": null,
         "open": true, "command": "ssh", "address": "192.0.2.7"}
      ]
    }

If something is refused
-----------------------

The answer says why, and nothing is changed:

.. code-block:: json

    {"error": "the user \"alice\" already exists"}

.. list-table::
   :header-rows: 1

   * - Code
     - Meaning
   * - ``400``, ``415``
     - What you sent is not JSON
   * - ``401``, ``403``
     - No valid token, or a token which only reads
   * - ``404``
     - It doesn't exist
   * - ``409``
     - This name or this key is already used
   * - ``422``
     - A field is wrong or unknown

``warnings`` in an answer: the change is done, but there is something to check.
