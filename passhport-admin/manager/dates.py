# -*-coding:Utf-8 -*-
"""Dates typed by the admin"""


def complete_date(date):
    """2027-3 -> 2027-03-01, None: no end"""
    if date.strip().lower() in ("none", "null", "unlimited"):
        return None
    day, _, hour = date.strip().partition("T")
    day = ([d.zfill(2) for d in day.split("-") if d] + ["01", "01"])[:3] \
        if day.count("-") < 3 else [day]
    hour = ([h.zfill(2) for h in hour.split(":") if h] + ["00", "00"])[:3] \
        if hour.count(":") < 3 else [hour]
    return "-".join(day) + ("T" + ":".join(hour) if len(hour) == 3 else "")
