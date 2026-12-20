# -*-coding:Utf-8 -*-
"""pytest bootstrap for passhweb: config.py reads passhweb.ini next to
sys.path[0], and the session secret file must not be the real one."""
import os
import sys
import tempfile

PASSHWEB_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PASSHWEB_DIR)
os.environ.setdefault("PASSHWEB_TEST_DIR", tempfile.mkdtemp(prefix="passhweb-"))
# config.py reads sys.path[0]/passhweb.ini: import it while sys.path[0] is
# this directory (pytest prepends the test directories later)
import config  # noqa: E402,F401
