#!/bin/bash
# First administrator, then the rescue key of the targets:
#   docker compose exec passhport setup
TOOLS=/home/passhport/passhport/tools/bin
bash "${TOOLS}/passhport-first-admin.sh" || exit 1
[ -s /home/passhport/.ssh/rescue.pub ] || bash "${TOOLS}/passhport-rescue-key.sh"
echo
echo "Key of this bastion, to add on your servers (~/.ssh/authorized_keys):"
cat /home/passhport/.ssh/id_ed25519.pub
