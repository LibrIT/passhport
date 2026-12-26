#!/usr/bin/env python
# -*-coding:Utf-8 -*-
"""Read the distribution of every target, and find the ones which don't answer
any more (home page of passhweb). Started in the background by the update and by
passhweb. Nothing is written on the targets."""
import os

from app import app
from app.views_mod.target import system

if hasattr(os, "nice"):
    os.nice(10)
with app.app_context():
    if not system.check_all():
        print("Already in progress")
