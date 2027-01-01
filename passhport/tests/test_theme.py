# -*-coding:Utf-8 -*-
"""Colors of the SSH menu"""
import re

from ui_utils import theme

TERM = {"TERM": "xterm-256color"}


def test_no_color_by_default():
    for name, environ in (("", TERM), ("light", TERM), ("other", TERM),
                          ("nord", {}), ("nord", {"TERM": "vt100"}),
                          ("nord", dict(TERM, NO_COLOR="1"))):
        assert theme.painter(name, environ)("name", "web01") == "web01"


def test_only_colors_are_added():
    for name in theme.COLORS:
        paint = theme.painter(name, TERM)
        for kind in ("title", "number", "name"):
            text = paint(kind, "web01")
            assert text != "web01"
            assert re.sub(r"\033\[[0-9;]*m", "", text) == "web01"
            assert text.endswith("\033[0m")
