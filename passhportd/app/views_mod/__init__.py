# -*-coding:Utf-8 -*-

import flask
from app import app

from . import utilities as utils

@app.errorhandler(404)
def page_not_found(error):
    if flask.request.path.startswith("/api/v1/"):
        return {"error": "no such address"}, 404
    return utils.response("ERROR: You must fill the requested fields", 404)


@app.errorhandler(405)
def method_not_allowed(error):
    if flask.request.path.startswith("/api/v1/"):
        return {"error": "use " + ", ".join(sorted(
            error.valid_methods or []))}, 405, {
                "Allow": ", ".join(error.valid_methods or [])}
    return error
