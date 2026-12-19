from datetime import UTC, datetime
from typing import Any, cast

from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from hoops_planner.core.exports.calendar_export import (
    DEFAULT_GAME_DURATION,
    TASK_LABELS,
    UID_DOMAIN,
    ics_utc,
)
from hoops_planner.core.models import Game, Task


class GameIcsQuerySerializer(serializers.Serializer):
    """Validates the ``game_ics`` query string.

    Declarative replacement for the manual query-param checks:
    ``game_id`` must be present and a valid database id (a miss is a 404
    with a clear message), and an optional ``task_id`` must be an
    integer. The "``task_id`` belongs to the game" rule is enforced in
    the view, since that comparison needs both objects.
    """

    game_id = serializers.IntegerField()
    task_id = serializers.IntegerField(required=False)

    def validate_game_id(self, value: int) -> int:
        return get_object_or_404(Game, pk=value).pk


def game_ics(request: HttpRequest) -> HttpResponse:
    """GET /api/game_ics/?game_id=<id>[&task_id=<id>]

    Export a single game as an .ics calendar event.

    A plain Django view (no view class needed): a single public GET
    endpoint wired directly in ``core/urls.py``, so it never passes
    through DRF's authentication/permission machinery — the global
    ``IsAuthenticated`` default does not apply here. Public access is
    intentional: the link is embedded in distributed PDFs, so members
    without an account must be able to subscribe.

    Query params are validated by ``GameIcsQuerySerializer``: 400 when
    ``game_id`` is missing or not an integer, 404 when no game has that
    id. ``task_id`` (optional) makes the event task-specific.
    """
    params = GameIcsQuerySerializer(data=request.GET)
    try:
        params.is_valid(raise_exception=True)
    except ValidationError as exc:
        return HttpResponse(str(exc.detail), status=400, content_type="text/plain")
    validated = cast(dict[str, Any], params.validated_data)
    game = Game.objects.get(pk=validated["game_id"])

    # Optional task_id makes the event task-specific (e.g. "Fluiten Vido X12 vs ...")
    task = None
    task_id = validated.get("task_id")
    if task_id is not None:
        task = Task.objects.filter(pk=task_id, game=game).first()

    ics_bytes = _generate_single_game_ics(game, task)
    filename = _ics_filename(game, task)
    return HttpResponse(
        ics_bytes,
        content_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


def _ics_filename(game: Game, task: Task | None) -> str:
    """Download filename; gains the task label when the event is task-specific."""
    label = f"{TASK_LABELS.get(task.task_type, task.task_type)} " if task else ""
    return f"{label}{game.own_team} vs {game.opponent} {game.date.isoformat()}.ics"


def _generate_single_game_ics(game: Game, task: Task | None = None) -> bytes:
    """Generate a .ics file for a single game (public endpoint — no PII)."""
    dtstart = datetime.combine(game.date, game.time)
    dtend = dtstart + DEFAULT_GAME_DURATION
    if task:
        label = TASK_LABELS.get(task.task_type, task.task_type)
        summary = f"{label} {game.own_team} vs {game.opponent}"
    else:
        summary = f"{game.own_team} vs {game.opponent}"
    location = f"{game.location or 'Den Ekkerman'} - Court {game.court}"

    uid = f"task-{task.pk}" if task else f"game-{game.pk}"
    dtstamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

    ics_content = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//Hoops Planner//Game Event//EN\r\n"
        "BEGIN:VEVENT\r\n"
        f"UID:{uid}@{UID_DOMAIN}\r\n"
        f"DTSTAMP:{dtstamp}\r\n"
        f"DTSTART:{ics_utc(dtstart)}\r\n"
        f"DTEND:{ics_utc(dtend)}\r\n"
        f"SUMMARY:{summary}\r\n"
        f"LOCATION:{location}\r\n"
        "STATUS:CONFIRMED\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )

    return ics_content.encode("utf-8")
