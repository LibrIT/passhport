# -*-coding:Utf-8 -*-

"""Contains functions to establish ssh connections"""

# Compatibility 2.7-3.4
from __future__ import absolute_import
from __future__ import unicode_literals

import os, requests, shlex, signal, sys

from .cut import AccessEnded

def connect(target, filelog, login, port, sshoptions, pid, url_passhport, 
            cert, ssh_script, username, targetname, originalcmd, expires_at,
            origin):
    """ Simply launch the ssh connection or execute the ssh command"""
    if not originalcmd:
        # We replace this process by the connexion to free some memory
        os.execl("/bin/bash", " ",
                 ssh_script,
                 filelog, str(port), login, target, str(pid),
                 url_passhport, cert, username, targetname, expires_at,
                 origin, sshoptions)

    else:
        ssh_args = [
                '/usr/bin/ssh', # argv[0] in C, ignored in execv
                '-p' + str(port),
            ]
        ssh_args += shlex.split(sshoptions)
        # "--": what the user typed is only the command, for the target
        ssh_args += [ '--', login + '@' + target, originalcmd ]

        newpid = os.fork()
        if newpid == 0:
            os.execv('/usr/bin/ssh', ssh_args)
        else:
            # Close stdin & stdout to not interfere with the ssh command
            sys.stdin.close()
            sys.stdout.close()

            # Log stuff
            f = open(filelog, "w")
            f.write("DIRECT COMMAND --- " + originalcmd + "\n")
            f.close()

            # Wait the end of the child process execution
            try:
                status = os.waitpid(newpid, 0)[1]
            except AccessEnded:
                print("PaSSHport: your access ended.", file=sys.stderr)
                os.kill(newpid, signal.SIGTERM)
                status = os.waitpid(newpid, 0)[1]

            # Log stuff
            url = url_passhport + "internal/connection/ssh/endsession/" + str(pid)
            try:
                if cert != "/dev/null": 
                    r = requests.get(url, verify=cert)
                else:
                    r = requests.get(url)

            except requests.RequestException as e:
                print("ERROR: " + str(e), file=sys.stderr)

            # Exit status of the command on the target
            if os.WIFEXITED(status):
                return os.WEXITSTATUS(status)
            return 1
