"""Date and time helpers. Everything is stored as UTC epoch seconds; shown in local time."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def parse_when(value: str | None, tz: ZoneInfo) -> float | None:
    """Parse an ISO 8601 date/time from the model. Naive values are local time.

    A bare date ("2026-12-05") means 09:00 local that day.
    """
    if not value:
        return None
    v = value.strip().replace("Z", "+00:00")
    try:
        if len(v) == 10:
            dt = datetime.fromisoformat(v).replace(hour=9, tzinfo=tz)
        else:
            dt = datetime.fromisoformat(v)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=tz)
    except ValueError:
        return None
    return dt.timestamp()


def local_now(tz: ZoneInfo) -> datetime:
    return datetime.now(tz)


def describe_now(tz: ZoneInfo) -> str:
    now = local_now(tz)
    return now.strftime("%A %d %B %Y, %H:%M") + f" ({tz.key}, UTC{now.strftime('%z')})"


def fmt(ts: float | None, tz: ZoneInfo) -> str:
    if not ts:
        return "no date"
    return datetime.fromtimestamp(ts, tz).strftime("%a %d %b %H:%M")


def human_delta(ts: float, now: float | None = None) -> str:
    now = now or time.time()
    d = ts - now
    past = d < 0
    d = abs(d)
    if d < 3600:
        s = f"{int(d // 60)} min"
    elif d < 86400:
        s = f"{d / 3600:.0f} h"
    else:
        s = f"{d / 86400:.0f} days"
    return f"{s} ago" if past else f"in {s}"


def next_local_time(hhmm: str, tz: ZoneInfo, after: datetime | None = None) -> datetime:
    after = after or local_now(tz)
    h, m = (int(x) for x in hhmm.split(":"))
    cand = after.replace(hour=h, minute=m, second=0, microsecond=0)
    return cand if cand > after else cand + timedelta(days=1)
