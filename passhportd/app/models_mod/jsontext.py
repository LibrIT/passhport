# -*-coding:Utf-8 -*-

"""JSON of the API: quotes, backslashes and line breaks in names or
comments must not break the answers"""
import json


def to_json(data):
    """Return a dict as a JSON object, one key per line. Values are text
       ("None" if not set), except the lists"""
    return json.dumps({k: v if isinstance(v, list) else format(v)
                       for k, v in data.items()},
                      indent=0, ensure_ascii=False)


def to_json_list(dicts):
    """Return the JSON objects of these dicts, separated by commas"""
    return ",".join([to_json(d) for d in dicts])
