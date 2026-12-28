"""Reminders as standard ``.ics`` files, which every calendar app can open."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from icalendar import Alarm, Calendar, Event

from fineprint.actions.models import Reminder

AT = time(9, 0)
LENGTH = timedelta(minutes=15)


def starts_at(reminder: Reminder, zone: ZoneInfo) -> datetime:
    return datetime.combine(reminder.day, AT, zone)


def to_ics(reminder: Reminder, uid: str, now: datetime, zone: ZoneInfo) -> bytes:
    """Times are written in UTC, so no calendar app has to understand our time zone."""
    start = starts_at(reminder, zone).astimezone(UTC)
    calendar = Calendar()
    calendar.add("prodid", "-//Fine Print//Reminders//EN")
    calendar.add("version", "2.0")
    calendar.add("method", "PUBLISH")
    event = Event()
    event.add("uid", f"{uid}@fineprint.local")
    event.add("dtstamp", now.astimezone(UTC))
    event.add("dtstart", start)
    event.add("dtend", start + LENGTH)
    event.add("summary", reminder.title)
    event.add("description", reminder.notes)
    event.add("transp", "TRANSPARENT")
    alarm = Alarm()
    alarm.add("action", "DISPLAY")
    alarm.add("description", reminder.title)
    alarm.add("trigger", timedelta(0))
    event.add_component(alarm)
    calendar.add_component(event)
    return bytes(calendar.to_ical())
