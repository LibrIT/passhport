#! /bin/bash

PASSHPORT_HOST_WITH_PORT=$1
RECIPIENT=$2

/home/passhport/passhport-run-env/bin/python3 /home/passhport/passhport/tools/bin/passhportd-call --insecure --url https://${PASSHPORT_HOST_WITH_PORT}/ reporting/weekly/4 | /usr/bin/mail -s "PaSSHport weekly report" ${RECIPIENT}

