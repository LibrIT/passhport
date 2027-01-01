PaSSHport with Docker
========================

Two containers: the bastion (SSH and web) and its PostgreSQL database.

Install
-------

On a Linux server, as root:

.. code-block:: none

  bash <(curl -fsSL https://raw.githubusercontent.com/LibrIT/passhport/master/tools/docker/install.sh)

The script installs Docker if it is missing (Debian 13, Ubuntu), asks the name and the ports of the bastion, then creates the first administrator. Everything is in ``/opt/passhport``.

The SSH server of the machine often uses the port 22 already. The script offers to exchange: 22 for PaSSHport (easier for the users), another port for the machine. It leaves the port 22 of the machine only once you have checked the new one. To go back:

.. code-block:: none

  cd /opt/passhport
  docker compose stop passhport
  rm /etc/ssh/sshd_config.d/00-passhport-docker.conf
  systemctl daemon-reload
  systemctl try-restart ssh.socket
  systemctl reload ssh
  sed -i 's/^SSH_PORT=.*/SSH_PORT=2222/' .env
  docker compose up -d

Update
------

Run the same command again, every month for example: the containers also get the security updates of Debian and PostgreSQL. The SSH connections are cut. The database is saved in ``/opt/passhport/backups`` before a change of its structure.

Windows servers
---------------

The relay of the remote desktops adds about 400 MB to the image: it is not there by default. In
``/opt/passhport``, add these lines to the file ``.env``:

.. code-block:: none

  COMPOSE_FILE=compose.yaml:compose.rdp.yaml
  RDP_PORT=3389

Then:

.. code-block:: none

  docker compose up -d --build
  docker compose exec passhport /home/passhport/passhport/tools/bin/passhport-rdp.sh on

See :doc:`remote-desktop`.

Everyday commands
-----------------

In ``/opt/passhport``:

.. code-block:: none

  docker compose exec passhport passhport-admin user list
  docker compose exec passhport nano /etc/passhport/passhportd.ini
  docker compose exec passhport systemctl restart apache2
  docker compose logs -f passhport
  docker compose exec passhport backup
  docker compose exec passhport restore /var/backups/passhport/<file>

- Ports and name: file ``.env``, then ``docker compose up -d``.
- Docker opens these ports itself: ``ufw`` doesn't block them. Filter them in front of the machine if needed.
- The backups are in ``/opt/passhport/backups``: copy them to another machine. The recordings of the sessions are not in them. A backup made without Docker can't be restored here.
- Mails: there is no mail server in the container, write the address of yours in ``NOTIF_SMTP`` (``passhportd.ini``).
- This machine as a target: use its IP address, its name is the one of the container.
- Your own web certificate: copy it with ``docker compose cp web-cert.pem passhport:/home/passhport/certs/web-cert.pem``, its key in the same way (``web-key.pem``), then restart apache2.
- ``docker compose down`` keeps the data. ``docker compose down -v`` **deletes everything**: users, keys, recordings.
