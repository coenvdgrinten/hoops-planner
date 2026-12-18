"""Public single-game calendar export."""

from datetime import datetime

from django.http import HttpResponse
from rest_framework.decorators import permission_classes
from rest_framework.permissions import AllowAny

from hoops_planner.core.exports.calendar_export import (
    DEFAULT_GAME_DURATION,
    TASK_LABELS,
)
from hoops_planner.core.models import Game, Task


@permission_classes([AllowAny])
def game_ics(request):
    """Export a single game as an .ics calendar event (public endpoint)."""
    game_id = request.GET.get("game_id")
    if not game_id:
        return HttpResponse(
            "game_id parameter is required",
            status=400,
            content_type="text/plain",
        )
    try:
        game = Game.objects.get(pk=game_id)
    except Game.DoesNotExist:
        return HttpResponse(
            "Game not found",
            status=404,
            content_type="text/plain",
        )

    # Optional task_id makes the event task-specific (e.g. "Fluiten Vido X12 vs ...")
    task = None
    task_id = request.GET.get("task_id")
    if task_id:
        task = Task.objects.filter(id=task_id, game=game).first()

    ics_bytes = _generate_single_game_ics(game, task)
    label = ""
    if task:
        label = f"{TASK_LABELS.get(task.task_type, task.task_type)} "
    filename = f"{label}{game.own_team} vs {game.opponent} {game.date.isoformat()}.ics"
    return HttpResponse(
        ics_bytes,
        content_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


def _generate_single_game_ics(game: Game, task=None) -> bytes:
    """Generate a .ics file for a single game (public endpoint — no PII)."""
    dtstart = datetime.combine(game.date, game.time)
    dtend = dtstart + DEFAULT_GAME_DURATION
    if task:
        label = TASK_LABELS.get(task.task_type, task.task_type)
        summary = f"{label} {game.own_team} vs {game.opponent}"
    else:
        summary = f"{game.own_team} vs {game.opponent}"
    location = f"{game.location or 'Den Ekkerman'} - Court {game.court}"

    ics_content = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//Hoops Planner//Game Event//EN\r\n"
        "BEGIN:VEVENT\r\n"
        f"DTSTART:{dtstart.strftime('%Y%m%dT%H%M%S')}\r\n"
        f"DTEND:{dtend.strftime('%Y%m%dT%H%M%S')}\r\n"
        f"SUMMARY:{summary}\r\n"
        f"LOCATION:{location}\r\n"
        "STATUS:CONFIRMED\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )

    return ics_content.encode("utf-8")
