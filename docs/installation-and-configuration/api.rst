API
===

Users, servers, groups, accesses and connections, for your scripts. Everything is JSON, and
``GET`` never changes anything.

.. warning::

   A token has **all the rights of a superadmin**. For monitoring or reports, use one which can
   only read.

First call
----------

On the bastion, no token is needed. From another machine, open the API first
(:doc:`api-remote-access`), then ask for a token with the SSH key of a superadmin:

.. code-block:: none

    API=https://bastion.example.org:5000/api/v1
    TOKEN=$(ssh passhport@bastion.example.org api-token read)
    curl -H "Authorization: Bearer $TOKEN" $API/users

``api-token read`` gives a token which only reads, ``api-token`` one which can change everything.
Both end after 12 hours: ``api-token read 48`` for 48 hours.

Example: somebody arrives, somebody leaves
------------------------------------------

.. code-block:: none

    TOKEN=$(ssh passhport@bastion.example.org api-token)
    api() { curl -sS --fail-with-body -X "$1" "$API$2" -H "Authorization: Bearer $TOKEN" \
            ${3:+-H "Content-Type: application/json" -d "$3"}; }

    # Alice arrives, with an access to web01 for 3 months, and to the servers of her team
    api POST /users "{\"name\": \"alice\", \"ssh_key\": \"$(cat alice.pub)\", \"mfa_method\": \"choice\"}"
    api PUT /targets/web01/users/alice '{"expires": "2027-03-31"}'
    api PUT /usergroups/developers/users/alice

    # What can she reach?
    api GET /users/alice/access

    # She leaves: her account, her keys and her accesses are removed. The log of her
    # connections stays
    api DELETE /users/alice

Addresses
---------

After ``/api/v1``. ``POST`` creates, ``PATCH`` changes only the fields you give, ``DELETE`` can't
be undone.

.. list-table::
   :header-rows: 1

   * - Address
     - What it does
   * - ``GET /users``, ``POST /users``
     - List, create
   * - ``GET /users/NAME``, ``PATCH /users/NAME``, ``DELETE /users/NAME``
     - One user
   * - ``GET /users/NAME/access``
     - Every server this user can reach now, through the groups too
   * - ``GET /users/NAME/keys``, ``POST /users/NAME/keys``, ``DELETE /users/NAME/keys/KEY``
     - SSH keys. ``KEY`` is the ``id`` of the list
   * - ``GET /targets``, ``POST /targets``
     - List, create
   * - ``GET /targets/NAME``, ``PATCH /targets/NAME``, ``DELETE /targets/NAME``
     - One server
   * - ``GET /usergroups``, ``POST /usergroups``
     - List, create. The same for ``/targetgroups``
   * - ``GET /usergroups/NAME``, ``PATCH /usergroups/NAME``, ``DELETE /usergroups/NAME``
     - One group. The same for ``/targetgroups``
   * - ``GET /targets/NAME/users``, ``PUT /targets/NAME/users/USER``,
       ``DELETE /targets/NAME/users/USER``
     - Who is attached to it, give an access, remove it
   * - ``GET /connections``
     - The most recent first, 50 by page

The last ``users`` line works in the same way for:

.. list-table::
   :header-rows: 1

   * - Of
     - What
     - With an end
   * - ``/targets/NAME``
     - ``users``, ``usergroups``
     - yes
   * - ``/targetgroups/NAME``
     - ``users``, ``usergroups``
     - yes
   * - ``/targetgroups/NAME``
     - ``targets``, ``targetgroups``
     - no
   * - ``/usergroups/NAME``
     - ``users``, ``managers``, ``usergroups``
     - no

``{"expires": "2027-03-31T18:00"}`` ends an access, in the time of the bastion. ``2027-03-31`` alone
is the beginning of this day, ``null`` removes the end. ``PUT`` can be sent again: without
``expires``, the date of an access which exists doesn't change.

Filters of the connections: ``user`` and ``target`` (a part of the name), ``from`` and ``to`` (days),
``open=true``, ``page``. Example: ``/connections?user=alice&from=2026-12-01``.

Fields
------

- **User:** ``name``, ``comment``, ``superadmin``, ``mfa_method`` (``none``, ``choice``, ``totp``,
  ``fido2``), and to create ``ssh_key``, or ``"web_only": true`` for an account without SSH key.
- **Server:** ``name`` and ``hostname`` (required), ``type`` (``ssh``, ``postgresql``, ``mysql``,
  ``oracle``), ``login`` (``root``), ``port``, ``ssh_options``, ``comment``, ``change_password``,
  ``change_key``, ``session_hours``.
- **Group:** ``name``, ``comment``.

Answers
-------

The lists are in ``{"items": [...]}``. An error is ``{"error": "why"}``:

- ``400``, ``415``: the request is not JSON.
- ``401``, ``403``: no valid token, or a token which only reads.
- ``404``: it doesn't exist.
- ``409``: this name or this key is already used.
- ``422``: a field is wrong or unknown, nothing was changed.
