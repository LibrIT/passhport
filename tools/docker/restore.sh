#!/bin/bash
# Restore a backup, then restart the container: the database is brought to the
# version of this image, the ports and the name are the ones of .env again
bash /home/passhport/passhport/tools/bin/passhport-restore.sh "$@" || exit 1
echo "PaSSHport restarts."
kill 1
