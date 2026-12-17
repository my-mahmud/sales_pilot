"""Daily schedule maths for lead sources ("run every day at HH:MM in <tz>")."""

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def parse_schedule_time(value: str) -> time | None:
    match = _TIME_RE.match(value or "")
    if not match:
        return None
    return time(int(match.group(1)), int(match.group(2)))


def is_valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def next_daily_run(schedule_time: str, tz_name: str, *, after: datetime) -> datetime:
    """The first moment strictly after `after` that is `schedule_time` local
    time in `tz_name`, returned in UTC.

    Built from the local *date* plus the wall-clock time (not by adding 24h to
    the previous run), so the run stays at e.g. 09:00 local across DST changes.
    """
    run_time = parse_schedule_time(schedule_time)
    if run_time is None:
        raise ValueError(f"Invalid schedule time: {schedule_time!r}")
    tz = ZoneInfo(tz_name)
    local_now = after.astimezone(tz)
    day: date = local_now.date()
    for _ in range(3):
        candidate = datetime.combine(day, run_time, tzinfo=tz)
        if candidate > local_now:
            return candidate.astimezone(timezone.utc)
        day += timedelta(days=1)
    raise AssertionError("unreachable: a daily slot always exists within two days")
