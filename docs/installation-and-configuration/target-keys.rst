One SSH key per target
======================

After the installation, the key of the bastion (``/home/passhport/.ssh/id_ed25519``) opens every target.
PaSSHport can give each target its own key, and replace it every month: a stolen key opens one server only,
and not for long.

How it works
------------

You still put the public key of the bastion on a new target. Then, at the end of its first interactive
session, PaSSHport:

1. adds a new key, used for this target only;
2. opens a real connection with it;
3. removes the previous key: the first time, the one of the bastion.

No key at all on a new target? If a user can log in with a password, PaSSHport uses their connection to put
its key there at the end of the session, then goes on with the steps above. The other users of this target
then don't need the password any more.

It does the same later, at the end of a session, when the key is older than 30 days.

If a step fails, the previous key stays and works. The reason is shown on the page of the target. The keys
are stored in the database, encrypted like the target passwords.

The rescue key: do this first
-----------------------------

As the keys change, a backup of PaSSHport is quickly out of date: restored, it doesn't open the targets used
since. A **rescue key** stays on every target for this day. Nothing is changed on the targets before it
exists. The update and the installation offer to create it, or as root:

.. code-block:: none

    /home/passhport/passhport/tools/bin/passhport-rescue-key.sh

Its private part is shown **once** and is not kept on the bastion. **Save it offline** (password manager,
safe): it opens all the targets, without PaSSHport.

To use it, connect to the target and give the key of the bastion back. PaSSHport uses it by itself, and
replaces it at the end of the next session:

.. code-block:: none

    ssh -i rescue_key root@target
    echo "<content of /home/passhport/.ssh/id_ed25519.pub of the bastion>" >> ~/.ssh/authorized_keys

A target restored from a snapshot
---------------------------------

It only accepts the key it had at that time. PaSSHport keeps the last 24 keys of each target, and tries the
last two by itself. At the end of the session, it gives the target a new key at once and sends a mail to the
admins (``[NOTIFICATIONS]`` of ``passhportd.ini``): who connected, where, with which key. For an older snapshot, open the page of the target in passhweb: **Find the key which
works** tries them all, or choose one by its date.

Settings
--------

* **How often:** ``TARGET_KEY_DAYS`` in the ``[TARGETKEYS]`` section of ``passhportd.ini`` (default: 30 days,
  0: at the end of each session).
* **For all the targets:** page *Administration* of passhweb, or ``TARGET_KEY_ROTATION`` in the
  ``[TARGETKEYS]`` section of ``passhportd.ini`` (default: ``True``). Switched off, the targets keep the key
  they have.
* **For one target:** *Change the SSH key regularly* on its page, or
  ``passhport-admin target edit <name> --newchangekey=no``.

Good to know
------------

* **Ansible, Puppet...** If a tool writes ``authorized_keys``, it puts the key of the bastion back:
  PaSSHport uses it, replaces it again and sends the same mail. Switch the option off for these targets if you want
  the tool to decide.
* **Network devices** without a usual ``~/.ssh/authorized_keys`` keep the key of the bastion.
* **scp, rsync and direct commands** use the key of the target, but don't change it.
* **Restrictions** of the replaced line (``from="..."``) are copied, on the rescue key too.
* **Same account, several targets**, even with different host names: PaSSHport recognises the server by its
  SSH fingerprint. The key of the bastion stays until each of these targets has its own key, and a target
  created later is opened with the key of the other one.
* **Another program uses the key of the bastion** on a target? Switch the option off for this target.
* **Several nodes:** they must share the database and the SALT. Copy ``/home/passhport/.ssh/rescue.pub`` to
  the other nodes.
