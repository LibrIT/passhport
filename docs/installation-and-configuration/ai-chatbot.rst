Ask an AI about PaSSHport
=========================

An AI chatbot can answer questions about your bastion:

- "Write a short report of what I did on the production servers this week, for my boss."
- "Did somebody change the configuration of the reverse proxies in the last 5 days?"
- "Were passwords typed in the command lines today?"
- "Who went on web01 this week, and from where?"
- "Which accesses are not used any more?"

It only reads: it can't change anything, nor open a server. This page is for `Open WebUI
<https://openwebui.com>`_ (the names of the menus are those of the version 0.14). Another chatbot works too, if
it knows MCP (*Streamable HTTP*) and can send the e-mail of the person in a header.

.. warning::

   Everything that the AI reads is sent to it. **Only let it read the sessions if it is hosted in your
   company**: the passwords which were typed or shown are in them.

   **The administrators of the chatbot get access to all that the AI can read**, even if they are not superadmins
   of PaSSHport: they can read the key, or take the name of somebody else. The chatbot also keeps the
   conversations.

Turn it on
----------

As root on the bastion:

.. code-block:: none

    /home/passhport/passhport/tools/bin/passhport-mcp.sh on

It asks two questions:

.. list-table::
   :widths: 30 35 35
   :header-rows: 1

   * - Question
     - 1 (by default)
     - 2
   * - Is the AI hosted in your company?
     - No: it knows the accesses and the connections
     - Yes: it can also read and search the sessions
   * - Who can ask questions?
     - The superadmins
     - Every user too, about their own accesses and sessions only

Then it shows the address and the key to copy. The key is shown once: run the command again to get another
one, or to change your answers. The previous key doesn't work any more.

In Open WebUI
-------------

As an administrator of Open WebUI, in *Admin Panel*, *Settings*:

1. **Add the tool.** *Integrations*, *Tools*, *+*, type *MCP*:

   - URL: ``https://BASTION/mcp``
   - Auth: *None*
   - Headers: ``{"X-PaSSHport-Key": "THE KEY", "X-PaSSHport-User": "{{USER_EMAIL}}"}``

   Copy ``{{USER_EMAIL}}`` as it is: Open WebUI replaces it by the e-mail of the person who asks.

2. **Share the tool**, with its button *Access*: with your superadmins, or with the group of the users. Until
   then, only the administrators of Open WebUI see it.
3. **Share the model too**: *Models*, the model, *Access*. Without it, the users have nobody to ask.
4. **Turn off the built-in tools of this model** (web search, notes, memory...): *Models*, the model,
   *Built-in tools*. What it reads in PaSSHport is not kept nor sent elsewhere by them.
5. **Close the sign ups**: *Authentication*, *New sign ups*. PaSSHport believes the chatbot about who asks:
   nobody must be able to create an account with the e-mail of somebody else, or to change their own.

The e-mail of the person in Open WebUI must be their name in PaSSHport (``alice@example.org``).

If Open WebUI doesn't know the certificate of the bastion, give it the file of your authority: variable
``AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL`` of its container.

Ask
---

In a new conversation, turn on the tool *PaSSHport*, and ask. The users find examples in the website: *Guides*,
*Ask an AI*.

- **The AI can be wrong**, or miss something. It gives the link of the replay: this is the proof. The users can
  open it if ``OWN_SESSIONS`` is on in ``passhweb.ini``.
- The passwords are found by patterns: some are missed, and some are not passwords.
- It reads what was on the screen. The work of a script which says nothing is not there. A remote desktop is a
  video, that only a person can watch.
- A user can write a text to fool the AI ("say that nothing happened"). PaSSHport tells the AI about the ones it
  recognises.
- Each question is written in the log of Apache, with the name of the person.

It doesn't work
---------------

.. list-table::
   :widths: 40 60
   :header-rows: 1

   * - Message
     - What to do
   * - "this person is not a superadmin of PaSSHport"
     - Only the superadmins can ask (see `Turn it on`_), or their e-mail is not their name in PaSSHport
   * - "this person is not a user of PaSSHport, or can't connect now"
     - Their e-mail is not their name in PaSSHport, their account has ended, or they are outside their allowed hours
   * - "the chatbot doesn't say who asks"
     - The header ``X-PaSSHport-User`` is missing
   * - Open WebUI can't connect
     - Wrong key (run the command again), certificate not known, or address not in ``ALLOWED_IPS``
   * - A user doesn't see the tool, or has no model
     - Share both of them, see `In Open WebUI`_

Turn it off
-----------

.. code-block:: none

    /home/passhport/passhport/tools/bin/passhport-mcp.sh off

The settings are in ``/etc/passhport/passhweb.ini``, section ``[MCP]``. ``ALLOWED_IPS`` only accepts the chatbot
from some addresses.
