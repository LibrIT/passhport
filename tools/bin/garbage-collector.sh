#!/bin/bash
# Remove crashed sessions. Uses the python of PaSSHport: wget (or curl)
# may not be installed. passhportd also does it when the live sessions are
# listed (passhweb).
/home/passhport/passhport-run-env/bin/python3 - <<'PY'
import requests, urllib3
urllib3.disable_warnings()
try:
    print(requests.get("https://localhost:5000/connection/ssh/checkandterminate",
                       verify=False, timeout=60).text)
except requests.RequestException as e:
    print("ERROR: " + str(e))
PY
