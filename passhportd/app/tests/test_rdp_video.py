# -*-coding:Utf-8 -*-
"""Video of a remote desktop: made once, never while the session is open"""
import os

import pytest

from app import db
from app.models_mod.logentry import Logentry
from app.views_mod import retention, sessions

from .test_rdp import LOG, post, ticket, win  # noqa: F401 (fixtures)
from .test_v1 import api  # noqa: F401 (fixture)


@pytest.fixture
def desktop(client, post, tmp_path, monkeypatch):  # noqa: F811
    """Id of a session which is over, and its files"""
    started = []
    monkeypatch.setattr(sessions.subprocess, "Popen",
                        lambda command, **kwargs: "video.sh" in str(command)
                        and started.append(command))
    home = post("enter", ticket=ticket(post))[1]
    post("open", session=home["session"],
         **dict(LOG, logfilepath=str(tmp_path) + "/"))
    path = tmp_path / LOG["logfilename"]
    path.write_bytes(b"recording")
    (tmp_path / (path.name + ".channels")).write_text("rdpdr\n")
    entry = Logentry.query.one()
    entry.endsessiondate = "20261231T130000"
    db.session.commit()
    return entry.id, path, started


def test_video(client, desktop):
    number, path, started = desktop
    url = "/internal/session/video/" + str(number)
    shown = client.get("/internal/session/show/" + str(number)).json
    assert shown["video"] is True and shown["replay"] is False
    assert client.get(url).status_code == 202
    assert os.path.samefile(started[0][-1], path)
    path.with_name(path.name + ".mp4").write_bytes(b"0123456789")
    assert client.get(url).data == b"0123456789" and len(started) == 1
    # Then only the video is kept
    path.unlink()
    path.with_name(path.name + ".channels").unlink()
    assert client.get("/internal/session/show/" + str(number)
                      ).json["video"] is True
    r = client.get(url, headers={"Range": "bytes=2-4"})
    assert r.status_code == 206 and r.data == b"234"


def test_no_video_while_it_is_open(client, desktop):
    number, _, started = desktop
    Logentry.query.one().endsessiondate = None
    db.session.commit()
    assert client.get("/internal/session/video/" + str(number)
                      ).status_code == 417
    assert not started


def test_not_tried_again_and_again(client, desktop):
    number, path, started = desktop
    path.with_name(path.name + ".mp4.failed").touch()
    assert client.get("/internal/session/video/" + str(number)
                      ).status_code == 417
    assert not started
    os.utime(path.with_name(path.name + ".mp4.failed"), (1, 1))
    assert client.get("/internal/session/video/" + str(number)
                      ).status_code == 202


def test_watching_is_always_in_the_log(client, desktop, caplog):
    number, path, _ = desktop
    sessions.WATCHED.clear()
    path.with_name(path.name + ".mp4").write_bytes(b"0123456789")
    for part, lines in (("bytes=1-", 1), ("bytes=5-", 1), ("bytes=0-9", 2)):
        client.get("/internal/session/video/" + str(number) + "?by=eve",
                   headers={"Range": part})
        assert caplog.text.count("SESSION READ") == lines


def test_raw_recording_is_never_given(client, desktop):
    number = str(desktop[0])
    for part in ("channels", "video", "failed"):
        assert client.get("/internal/session/file/" + number + "/" + part
                          ).status_code == 417


def test_files_deleted_with_the_session(desktop):
    _, path, _ = desktop
    path.with_name(path.name + ".mp4").write_bytes(b"x")
    assert retention.delete_files(str(path.parent), path.name) == 3
    assert not [f for f in path.parent.glob(path.name + "*")] \
        if path.parent.exists() else True
