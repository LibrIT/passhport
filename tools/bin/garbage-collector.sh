#!/bin/bash
# Remove crashed sessions (passhportd also does it when the live sessions
# are listed in passhweb). No wget needed: python of PaSSHport.
/home/passhport/passhport-run-env/bin/python3 \
    /home/passhport/passhport/tools/bin/passhportd-call \
    connection/ssh/checkandterminate
# Expired MFA sessions (passhportd also purges them at every check)
/home/passhport/passhport-run-env/bin/python3 \
    /home/passhport/passhport/tools/bin/passhportd-call \
    mfa/session/purge
