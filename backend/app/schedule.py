"""Conservative evaluation of ordinary weekly OSM hours; complex expressions remain unverified."""
import re
from datetime import date, datetime

WEEK = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
CLOCK = r"(?:[01]\d|2[0-3]):[0-5]\d"
DAY = r"(?:Mo|Tu|We|Th|Fr|Sa|Su)"


def minutes(clock):
    hour, minute = map(int, clock.split(":"))
    return hour * 60 + minute


def allows_visit(hours, day, clock, duration):
    if not hours:
        return None
    if hours == "24/7":
        return True
    periods = []
    for rule in hours.split(";"):
        match = re.fullmatch(rf"(?:({DAY}(?:[-,]{DAY})*)\s+)?(off|closed|{CLOCK}-(?:{CLOCK}|24:00)(?:,\s*{CLOCK}-(?:{CLOCK}|24:00))*)", rule.strip())
        if not match:
            return None
        weekdays, ranges = match.groups()
        days = set()
        for part in (weekdays or "Mo-Su").split(","):
            first, _, last = part.partition("-")
            i, j = WEEK.index(first), WEEK.index(last or first)
            days.update((i+k)%7 for k in range((j-i)%7+1))
        intervals = []
        if ranges not in ("off", "closed"):
            for interval in ranges.split(","):
                start, end = map(minutes, interval.strip().split("-"))
                if end <= start:
                    return None
                intervals.append((start,end))
        if day.weekday() in days:
            if not intervals:
                periods = []
            else:
                periods = intervals
    start = minutes(clock)
    return any(left <= start and start+duration <= right for left,right in periods)


def timed_event(events, day):
    if day < date.today():
        return None, None
    for event in sorted(events, key=lambda e: e.starts_at):
        if "T" not in event.starts_at:
            continue
        try:
            instant = datetime.fromisoformat(event.starts_at)
        except ValueError:
            continue
        if instant.date() == day:
            return event, instant.hour * 60 + instant.minute
    return None, None
