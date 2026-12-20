#! /bin/bash

PASSHPORT_HOST_WITH_PORT=$1
RECIPIENT=$2
(echo To:${RECIPIENT}; echo From:passhport; echo "Content-Type: text/html"; echo Subject: PaSSHport $(date  --date="yesterday" +%d/%m/%Y) daily report; echo; /home/passhport/passhport-run-env/bin/python3 /home/passhport/passhport/tools/bin/passhportd-call --insecure --url https://${PASSHPORT_HOST_WITH_PORT}/ reporting/daily) | /usr/sbin/sendmail -t

