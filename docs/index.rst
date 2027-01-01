.. meta::
   :description: Documentation of PaSSHport, the open source SSH bastion: who can reach which server, until when, and the replay of the recorded sessions.

PaSSHport: open source SSH bastion with session recording
=========================================================

Your main sysadmin leaves the company. Are you sure all their SSH accesses are revoked? And the interns? The contractor who came for two weeks?

With PaSSHport, everybody goes through one gateway: you decide who can reach which server, and you can replay what they did there.

.. image:: images/readme/how-it-works.svg
   :alt: Users connect to PaSSHport, which checks who they are, where they can go and until when, then opens and records the session on the server

* **You install it:** :doc:`installation on Debian <installation-and-configuration/installation-on-debian>`, then :doc:`getting started <getting-started>`.
* **You connect through it:** :doc:`first connection <user-side-usage/connect_to_passhport>`, :doc:`copy files <user-side-usage/scp>`, :doc:`second factor <user-side-usage/mfa>`.
* **You already have it:** :doc:`update <installation-and-configuration/upgrade>`.

.. toctree::
   :maxdepth: 2

   introduction
   installation-and-configuration/index
   getting-started
   passhport-admin/index
   user-side-usage/index

The code is on `GitHub <https://github.com/LibrIT/passhport>`__.
