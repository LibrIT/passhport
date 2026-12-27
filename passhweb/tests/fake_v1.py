# -*-coding:Utf-8 -*-
"""API v1 of passhportd for the tests (see requests_functions.v1). The real
one is used in test_real_api.py"""
from app import requests_functions as rf

ROLES = {"admin": "superadmin", "mgr": "manager", "bob": "user"}
USER = {"name": "", "comment": "", "superadmin": False, "mfa_method": "none",
        "mfa_state": None, "log_size_mb": None, "manager_of": [],
        "phones": [], "browser_keys": [], "ssh_keys": [
            {"id": "HASH1", "type": "ssh-ed25519", "comment": "pc",
             "ssh_key": "ssh-ed25519 AAAA pc", "added": None,
             "added_before": None, "old": False}]}
TARGET = {"name": "web01", "hostname": "h", "type": "ssh", "login": "root",
          "port": 22, "ssh_options": "", "comment": "",
          "change_password": False, "change_key": True, "session_hours": 12,
          "ssh_key": "key of the bastion", "system": None,
          "system_read": None, "unreachable_since": None,
          "unreachable_reason": None}


class Sent(list):
    """What is sent to passhportd: (address, data). For the API v1, the
       address is "PATCH users/bob".
       answers: {"users/bob": answer or (status, answer)}
       result: answer of the changes
       access: targets that everybody can reach, or {user: targets}"""
    def __init__(self):
        self.answers, self.result = {}, (200, {})
        self.access = ["web01", "root@web01"]

    def v1(self, method, *path, data=None, query=None):
        address = "/".join(path)
        rf.address(address, "api/v1/") # refused names
        if method != "GET":
            self.append((method + " " + address, data if data is not None
                         else query))
            return self.result
        if address in self.answers:
            answer = self.answers[address]
            return answer if isinstance(answer, tuple) else (200, answer)
        if path[0] == "users" and len(path) == 2:
            role = ROLES.get(path[1])
            return 200, dict(USER, name=path[1],
                             superadmin=role == "superadmin",
                             manager_of=["team"] if role == "manager" else [])
        if path[0] == "users" and path[2:] == ("access",):
            names = self.access if isinstance(self.access, list) else \
                self.access.get(path[1], [])
            return 200, {"items": [{"target": n, "type": "ssh", "expires":
                                    None, "hostname": "h"} for n in names]}
        if len(path) == 2:
            return 200, dict(TARGET, name=path[1])
        return 200, {"items": []}


def install(monkeypatch):
    sent = Sent()
    monkeypatch.setattr(rf, "v1", sent.v1)
    return sent
