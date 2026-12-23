# -*-coding:Utf-8 -*-
"""Users and targets of the connection log, deleted or not"""
import json

from app import requests_functions as rf


def test_deleted_names_are_not_links(monkeypatch):
    entry = {"Start date": "20261222T100000", "End date": "20261222T110000",
             "Logfile": "/f", "Target": "web01"}
    monkeypatch.setattr(rf, "get", lambda path: json.dumps({
        "0": dict(entry, User="alice"),
        "1": dict(entry, User="bob (deleted)"),
        "2": dict(entry, User="None")}))
    rows = json.loads(rf.get_target_lastconnections_datatable("web01"))["data"]
    assert "/edit/user/alice" in rows[0][2]
    assert rows[1][2] == "bob (deleted)" and rows[2][2] == "None"


def test_live_session_of_a_deleted_user(monkeypatch):
    monkeypatch.setattr(rf, "get", lambda path: json.dumps([
        {"Email": "bob (deleted)", "Target": "web01", "PID": "1",
         "Date": "0h01min"}]))
    row = json.loads(rf.get_current_ssh_connections())["data"][0]
    assert row[1] == "bob (deleted)" and "/edit/target/web01" in row[2]
