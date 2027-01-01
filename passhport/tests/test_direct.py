# -*-coding:Utf-8 -*-
"""Direct commands: ssh bastion target command"""
import os

import pytest

from connections_utils import ssh


@pytest.mark.parametrize("command", ["uptime", "-v uptime", "--help"])
def test_the_command_is_only_for_the_target(command, monkeypatch, tmp_path):
    """ssh reads no option after "--": neither the name of the server nor what
       the user typed can be one"""
    class Started(Exception):
        pass

    def execv(program, args):
        raise Started(args)
    monkeypatch.setattr(os, "fork", lambda: 0, raising=False)
    monkeypatch.setattr(os, "execv", execv)
    with pytest.raises(Started) as started:
        ssh.connect("10.0.0.1", str(tmp_path / "log"), "root", 2222,
                    "-o BatchMode=yes", 1, "", "", "", "lea", "web01",
                    command, "", None)
    args = started.value.args[0]
    end = args.index("--")
    assert args[1:end] == ["-p2222", "-o", "BatchMode=yes"]
    assert args[end + 1:] == ["root@10.0.0.1", command]
