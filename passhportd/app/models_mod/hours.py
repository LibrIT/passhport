# -*-coding:Utf-8 -*-
"""When a user can connect, as text: "mon-fri 08:00-19:00, sat 09:00-12:00".
Without days: every day. "fri 22:00-06:00" ends on Saturday. Always the time of
the bastion."""
import re
from datetime import timedelta

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
RANGE = re.compile(r"(?:([a-z]{3})(?:-([a-z]{3}))? )?"
                   r"([01]?\d|2[0-4]):([0-5]\d)-([01]?\d|2[0-4]):([0-5]\d)")
DAY = 24 * 60 # minutes


def ranges(text):
    """[(first day, last day, start, end)], ValueError if it is not well
       written. Days: 0 to 6. Start and end: minutes"""
    found = []
    for part in text.lower().split(","):
        part = re.sub(r"\s*-\s*", "-", " ".join(part.split()))
        match = RANGE.fullmatch(part)
        if not match:
            raise ValueError(part)
        first, last, *times = match.groups()
        start, end = (int(times[i]) * 60 + int(times[i + 1]) for i in (0, 2))
        days = (0, 6) if not first else \
            (DAYS.index(first), DAYS.index(last or first))
        if start == end or start >= DAY or end > DAY:
            raise ValueError(part)
        found.append(days + (start, end))
    return found


def clean(text):
    """The same text, always written the same way. "" if it is empty"""
    if not text.strip():
        return ""
    parts = []
    for first, last, start, end in ranges(text):
        days = "" if (first, last) == (0, 6) else DAYS[first] + (
            "-" + DAYS[last] if last != first else "") + " "
        parts.append(days + "%02d:%02d-%02d:%02d" % (divmod(start, 60) +
                                                     divmod(end, 60)))
    return ", ".join(parts)


def is_open(text, now):
    """True if a connection is allowed at this moment"""
    if not text:
        return True
    minute = now.hour * 60 + now.minute
    for first, last, start, end in ranges(text):
        # "sat-mon": the days after the first one
        length = (last - first) % 7
        today = (now.weekday() - first) % 7 <= length
        yesterday = (now.weekday() - 1 - first) % 7 <= length
        if start < end and today and start <= minute < end or \
           start > end and (today and minute >= start or
                            yesterday and minute < end):
            return True
    return False


def closes_at(text, now):
    """End of the hours which are open now, None if they never close"""
    if not text:
        return None
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    limits = {limit for _, _, start, end in ranges(text)
              for limit in (start, end)}
    moments = sorted(midnight + timedelta(days=day, minutes=limit)
                     for day in range(9) for limit in limits)
    # "08:00-12:00, 12:00-19:00" closes at 19:00
    return next((m for m in moments if m > now and not is_open(text, m)),
                None)
