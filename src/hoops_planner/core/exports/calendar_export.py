from datetime import UTC, datetime, timedelta

from django.db.models import QuerySet
from django.utils import timezone

from hoops_planner.core.models import Season, Task, TaskType

TASK_LABELS: dict[str, str] = {
    TaskType.REFEREE: "Fluiten",
    TaskType.SCORER: "Tafelen (Scorer)",
    TaskType.TIMER: "Tafelen (Timer)",
    TaskType.SECOND_24_OPERATOR: "Tafelen (24 sec.)",
}

# Assumed event length for calendar entries (a typical game plus warm-up).
DEFAULT_GAME_DURATION = timedelta(hours=2)

# Suffix for deterministic event UIDs (RFC 5545 wants <unique>@<host>).
UID_DOMAIN = "hoops-planner"


def ics_utc(value: datetime) -> str:
    """Format a naive club wall-clock datetime as a UTC ICS timestamp.

    Game times are stored as wall-clock times in ``settings.TIME_ZONE``.
    Converting to a UTC instant (trailing ``Z``) lets every calendar app
    show the event at the correct local time year-round, DST transitions
    included.

    Example (club time = Europe/Brussels):

    >>> ics_utc(datetime(2023, 1, 2, 14, 0))   # winter, CET (UTC+1)
    '20230102T130000Z'
    >>> ics_utc(datetime(2023, 7, 2, 14, 0))   # summer, CEST (UTC+2)
    '20230702T120000Z'

    Both events still *occur* at 14:00 club wall-clock time; the offset
    only differs because of daylight saving time.
    """
    aware = value.replace(tzinfo=timezone.get_current_timezone())
    return aware.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def export_schedule_ics(season: Season) -> bytes:
    """Generate an .ics calendar file with one event per task slot."""
    dtstamp = _now_stamp()
    lines = _calendar_header()
    for task in _season_tasks(season):
        lines.extend(_event_lines(task, dtstamp))
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines).encode("utf-8")


def _now_stamp() -> str:
    """The current UTC instant as an ICS timestamp.

    One value per export, shared by every event's DTSTAMP.
    """
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _calendar_header() -> list[str]:
    """The VCALENDAR wrapper properties every export starts with."""
    return [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Hoops Planner//Task Schedule//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]


def _season_tasks(season: Season) -> QuerySet[Task]:
    """All task slots of the season's games, in calendar order."""
    return (
        Task.objects.filter(game__season=season)
        .order_by("game", "task_type", "slot_number")
        .select_related("game")
    )


def _event_lines(task: Task, dtstamp: str) -> list[str]:
    """Render the VEVENT block for one task slot."""
    game = task.game
    dtstart = datetime.combine(game.date, game.time)
    dtend = dtstart + DEFAULT_GAME_DURATION
    return [
        "BEGIN:VEVENT",
        f"UID:{_event_uid(task)}",
        f"DTSTAMP:{dtstamp}",
        f"DTSTART:{ics_utc(dtstart)}",
        f"DTEND:{ics_utc(dtend)}",
        f"SUMMARY:{_event_summary(task)}",
        f"LOCATION:{game.location or 'Demo Arena'} - Court {game.court}",
        "STATUS:CONFIRMED",
        "END:VEVENT",
    ]


def _event_uid(task: Task) -> str:
    """The UID for a task slot's calendar event.

    Deterministic (derived from the task's primary key, per RFC 5545's
    ``<unique>@<host>`` form) so re-importing an updated export makes
    calendars update the existing event instead of creating a duplicate.

    Example for a task with ``pk=42``::

        task-42@hoops-planner
    """
    return f"task-{task.pk}@{UID_DOMAIN}"


def _event_summary(task: Task) -> str:
    """Calendar title for a task slot.

    The Dutch task label plus the fixture. Example for a REFEREE task on
    "Demo X14-1 vs Boston Celtics"::

        Fluiten Demo X14-1 vs Boston Celtics
    """
    label = TASK_LABELS.get(task.task_type, task.task_type)
    return f"{label} {task.game.own_team} vs {task.game.opponent}"
