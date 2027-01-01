# -*-coding:Utf-8 -*-
"""The relay reads what strangers send, with the account which has the SSH keys
of the targets. So the service only keeps what it needs: the files given here,
and no way to passhportd nor to a database for the programs in C.

Landlock, in Linux since 5.13 (network: 6.7). Without it, only the protections
of systemd are left, see tools/bin/passhport-rdp.sh"""
import ctypes
import os
import struct

LIBC = ctypes.CDLL(None, use_errno=True)
CREATE, ADD, RESTRICT = 444, 445, 446 # system calls, the same everywhere
NO_NEW_PRIVS = 38
# Rights on the files known by each version, and the ones to read or run
KNOWN = {1: 13, 2: 14, 3: 15, 4: 15}
READ = 1 << 0 | 1 << 2 | 1 << 3
ON_A_FILE = 1 << 0 | 1 << 1 | 1 << 2 | 1 << 14 | 1 << 15
CONNECT = 1 << 1


def version():
    """0 if this system doesn't have it"""
    return max(LIBC.syscall(CREATE, None, ctypes.c_size_t(0), 1), 0)


def call(number, *args):
    result = LIBC.syscall(number, *args)
    if result < 0:
        raise OSError(ctypes.get_errno(), "landlock")
    return result


def apply(files, network, scope, rules):
    """rules(add): add(type, content of the rule)"""
    ruleset = struct.pack("QQQ", files, network, scope)
    size = 24 if scope else 16 if network else 8
    fd = call(CREATE, ruleset, ctypes.c_size_t(size), 0)
    try:
        rules(lambda kind, rule: call(ADD, fd, kind, rule, 0))
        LIBC.prctl(NO_NEW_PRIVS, 1, 0, 0, 0)
        call(RESTRICT, fd, 0)
    finally:
        os.close(fd)


def only_files(read, write):
    """This process and its children only see these files and directories. They
       can't look into the other processes of the same account either"""
    abi = version()
    if not abi:
        return False
    everything = (1 << KNOWN.get(abi, 16)) - 1

    def rules(add):
        for paths, rights in ((read, READ), (write, everything)):
            for path in paths:
                try:
                    fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
                except OSError:
                    continue # not on this system
                try:
                    if not os.path.isdir(path):
                        rights &= ON_A_FILE
                    add(1, struct.pack("=Qi", rights & everything, fd))
                finally:
                    os.close(fd)
    # 6: no signal to the other processes
    apply(everything, 0, 2 if abi >= 6 else 0, rules)
    return True


def only_ports(ports):
    """Network of a program started here: only to these ports"""
    if version() >= 4:
        apply(0, CONNECT, 0, lambda add: [
            add(2, struct.pack("QQ", CONNECT, port)) for port in ports])
