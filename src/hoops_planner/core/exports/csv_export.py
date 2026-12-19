import csv
import io
from typing import Literal

from hoops_planner.core.models import (
    Game,
    Player,
    Season,
    Task,
    TaskAssignment,
    TaskType,
)

TASK_LABELS: dict[str, str] = {
    TaskType.REFEREE: "Referee",
    TaskType.SCORER: "Scorer",
    TaskType.TIMER: "Timer",
    TaskType.SECOND_24_OPERATOR: "24-sec Operator",
}

SCHEDULE_HEADER = [
    "date",
    "time",
    "court",
    "location",
    "half",
    "game_type",
    "home_team",
    "away_team",
    "task_type",
    "slot",
    "assigned_player",
    "player_team",
]

MEMBERS_HEADER = [
    "first_name",
    "last_name",
    "team",
    "is_coach",
    "referee_certification",
    "coached_teams",
    "is_exempt",
]


def export_schedule_csv(
    season: Season,
    half: Literal["1", "2"] | None = None,
    game_ids: list[int] | None = None,
) -> str:
    """Generate a CSV of the task schedule (one row per task) for a season.

    Each row carries the game details, the task type/slot, and the assigned
    player (with their team). Unassigned tasks list an empty assigned player.
    ``half`` ("1"/"2") or ``game_ids`` restrict which games are exported
    (issue #9); absent means the whole season. Returns the CSV as a string.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(SCHEDULE_HEADER)

    for game, task, assignment in _iter_task_rows(season, half, game_ids):
        writer.writerow(_schedule_row(game, task, assignment))

    return buffer.getvalue()


def _iter_task_rows(
    season: Season,
    half: Literal["1", "2"] | None,
    game_ids: list[int] | None,
):
    """Yield ``(game, task, assignment)`` rows for the schedule CSV.

    Loads games, tasks, and assignments in a few queries (no per-row
    queries): games in scope, their tasks, and their assignments (with
    player/team prefetched). A game with no tasks is skipped; an unassigned
    task yields ``assignment=None``.
    """
    games = _scoped_games(season, half, game_ids)
    tasks_by_game: dict[int, list[Task]] = {}
    for task in Task.objects.filter(game__in=games).order_by(
        "game", "task_type", "slot_number"
    ):
        tasks_by_game.setdefault(task.game_id, []).append(task)

    assignments_by_task: dict[int, list[TaskAssignment]] = {}
    for assignment in (
        TaskAssignment.objects.filter(task__game__in=games)
        .select_related("player", "player__team", "task")
        .order_by("task_id", "id")
    ):
        assignments_by_task.setdefault(assignment.task_id, []).append(assignment)

    for game in games:
        for task in tasks_by_game.get(game.id, []):
            assignments = assignments_by_task.get(task.id, [])
            if assignments:
                for assignment in assignments:
                    yield game, task, assignment
            else:
                yield game, task, None


def _scoped_games(
    season: Season,
    half: Literal["1", "2"] | None,
    game_ids: list[int] | None,
) -> list[Game]:
    """The season's games in export order, restricted by ``half``/``game_ids``."""
    games = season.games.all().order_by("date", "time", "court")
    if game_ids is not None:
        games = games.filter(pk__in=game_ids)
    elif half:
        games = games.filter(half=half)
    return list(games)


def _schedule_row(
    game: Game, task: Task, assignment: TaskAssignment | None
) -> list[str]:
    """One schedule CSV row: game details + task + assigned player."""
    player_name = ""
    player_team = ""
    if assignment is not None and assignment.player is not None:
        player_team = assignment.player.team.name if assignment.player.team else ""
        if _is_parent_assignment(task, assignment):
            player_name = f"Ouder van {assignment.player.full_name}"
        else:
            player_name = assignment.player.full_name
    return [
        game.date.isoformat() if game.date else "",
        game.time.strftime("%H:%M") if game.time else "",
        game.court,
        game.location or "",
        game.half or "",
        game.game_type,
        game.own_team.name if game.own_team else "",
        game.opponent or "",
        TASK_LABELS.get(task.task_type, task.task_type),
        str(task.slot_number),
        player_name,
        player_team,
    ]


def _is_parent_assignment(task: Task, assignment: TaskAssignment) -> bool:
    """True when the player is acting as a parent for this task.

    Only applies to SCORER/TIMER tasks on a ``parent_responsible`` team,
    where the player is a member or coach of that specific team — mirroring
    ``TaskAssignmentSerializer.get_is_parent`` and the PDF export.
    """
    if task.task_type not in (TaskType.SCORER, TaskType.TIMER):
        return False
    own_team = task.game.own_team
    if not own_team.parent_responsible:
        return False
    return own_team in assignment.player.all_teams


def export_members_csv() -> str:
    """Generate a CSV of all team members.

    The output matches the format expected by ``import_members`` so it can be
    re-imported as-is:

        first_name, last_name, team, is_coach, referee_certification,
        coached_teams, is_exempt

    Returns the CSV as a string.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(MEMBERS_HEADER)

    players = (
        Player.objects.select_related("team")
        .prefetch_related("coached_teams")
        .order_by("last_name", "first_name")
    )
    for player in players:
        writer.writerow(_member_row(player))

    return buffer.getvalue()


def _member_row(player: Player) -> list[str]:
    """One members CSV row; ``coached_teams`` is a comma-separated list."""
    coached = ",".join(t.name for t in player.coached_teams.all())
    return [
        player.first_name,
        player.last_name,
        player.team.name if player.team else "",
        str(player.is_coach),
        player.referee_certification,
        coached,
        str(player.is_exempt),
    ]
