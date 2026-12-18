"""Statistics computation for players and seasons."""

import datetime as dt
from collections import defaultdict
from datetime import date
from typing import Any

from django.db.models import Count

from hoops_planner.core.models import (
    Game,
    Player,
    Season,
    Task,
    TaskAssignment,
    TaskType,
)
from hoops_planner.core.services.eligibility import find_conflicting_assignments


def get_player_stats(
    player: Player,
    season: Season | None = None,
    half: str | None = None,
) -> dict[str, Any]:
    """Compute statistics for a single player, optionally filtered by season and half.

    This is the effective task count — the user-facing fairness metric also
    shown in the PDF export. The suggestion system's internal rank score is
    built on top of this rule (see ``suggestions.py``).

    Returns:
        {
            "total_tasks": int,
            "effective_tasks": float,  # with 2x multiplier for away days
                # and per-task custom multipliers
            "by_type": {TASK_TYPE: count, ...},
            "games_with_own_team": int,
            "games_without_own_team": int,
            "away_day_bonus": float,
        }
    """
    assignments = player.assignments.select_related("task__game")
    if season:
        assignments = assignments.filter(task__game__season=season)
    if half:
        assignments = assignments.filter(task__game__half=half)

    # Pre-fetch all dates any of the player's teams has a game.
    team_dates_qs = Game.objects.filter(own_team__in=player.all_teams)
    if season:
        team_dates_qs = team_dates_qs.filter(season=season)
    if half:
        team_dates_qs = team_dates_qs.filter(half=half)
    team_game_dates = set(team_dates_qs.values_list("date", flat=True))

    total = 0
    effective = 0.0
    by_type: dict[str, int] = defaultdict(int)
    games_with_own_team = 0
    games_without_own_team = 0
    away_day_bonus = 0.0

    for assignment in assignments:
        task = assignment.task
        game = task.game
        total += 1
        by_type[task.task_type] += 1

        has_own_game = game.date in team_game_dates

        # Day-based base: 2x when none of the player's teams plays that day.
        base = 1.0 if has_own_game else 2.0
        if has_own_game:
            games_with_own_team += 1
        else:
            games_without_own_team += 1
            # The away-day doubling contributes an extra 1x per task, scaled
            # by the task's custom multiplier.
            away_day_bonus += float(task.multiplier)
        effective += base * float(task.multiplier)

    return {
        "total_tasks": total,
        "effective_tasks": effective,
        "by_type": dict(by_type),
        "games_with_own_team": games_with_own_team,
        "games_without_own_team": games_without_own_team,
        "away_day_tasks": games_without_own_team,
        "away_day_bonus": away_day_bonus,
    }


def effective_multiplier_for(player: Player, game_date: date) -> int:
    """Day-based factor for one task on ``game_date``.

    Matches :func:`get_player_stats`: a task counts double (2) when none of
    the player's teams (including coached ones) has a game on that date, and
    single (1) otherwise. This is the day component only, a task's custom
    ``multiplier`` is applied on top by the callers.
    """
    has_own_game = Game.objects.filter(
        own_team__in=player.all_teams, date=game_date
    ).exists()
    return 1 if has_own_game else 2


def effective_multiplier_map(
    players: list[Player], game_dates: set[date]
) -> dict[int, dict[date, int]]:
    """Batch version of :func:`effective_multiplier_for`.

    Returns ``{player_id: {game_date: multiplier}}`` computed in a few queries
    instead of one per (player, date). Used to avoid N+Q when serializing many
    assignments at once.
    """
    if not players or not game_dates:
        return {}

    # Each player's responsible teams (own + coached), in one query.
    player_ids = [p.id for p in players]
    coached_map: dict[int, list[int]] = {}
    for row in (
        Player.objects.filter(id__in=player_ids)
        .prefetch_related("coached_teams")
        .values_list("id", "coached_teams__id")
    ):
        _, ct_id = row
        if ct_id is not None:
            coached_map.setdefault(row[0], []).append(ct_id)
    all_team_ids_by_player: dict[int, set[int]] = {
        p.id: {p.team_id} | set(coached_map.get(p.id, [])) for p in players
    }
    all_team_ids: set[int] = set().union(*all_team_ids_by_player.values())

    # Which of those teams have a game on which date.
    dates_with_game: dict[date, set[int]] = {}
    if all_team_ids:
        for d, tid in Game.objects.filter(
            own_team_id__in=all_team_ids, date__in=game_dates
        ).values_list("date", "own_team_id"):
            dates_with_game.setdefault(d, set()).add(tid)

    result: dict[int, dict[date, int]] = {}
    for p in players:
        team_ids = all_team_ids_by_player[p.id]
        result[p.id] = {
            d: (1 if team_ids & dates_with_game.get(d, set()) else 2)
            for d in game_dates
        }
    return result


def non_adjacent_own_team_games(
    players: list[Player],
    game: Game,
    window: dt.timedelta,
) -> set[int]:
    """Return ids of players whose own/coached team plays on ``game.date`` at a
    time *outside* ``window`` of ``game.time``.

    A player whose team plays right before/after the task is "already at the
    gym" and does not get flagged; only a same-day own-team game far enough
    away that it is a genuine second commitment is returned. Computed in a few
    queries so it can be called once per request.
    """
    if not players:
        return set()

    player_ids = [p.id for p in players]
    coached_map: dict[int, list[int]] = {}
    for row in (
        Player.objects.filter(id__in=player_ids)
        .prefetch_related("coached_teams")
        .values_list("id", "coached_teams__id")
    ):
        _, ct_id = row
        if ct_id is not None:
            coached_map.setdefault(row[0], []).append(ct_id)
    all_team_ids_by_player: dict[int, set[int]] = {
        p.id: {p.team_id} | set(coached_map.get(p.id, [])) for p in players
    }
    all_team_ids: set[int] = set().union(*all_team_ids_by_player.values())
    if not all_team_ids:
        return set()

    # Every own-team game on the task's date (excluding the task's own game).
    own_games = list(
        Game.objects.filter(own_team_id__in=all_team_ids, date=game.date)
        .exclude(pk=game.pk)
        .values_list("own_team_id", "time")
    )

    flagged: set[int] = set()
    for p in players:
        for tid in all_team_ids_by_player[p.id]:
            for gtid, gtime in own_games:
                if gtid != tid:
                    continue
                gap_min = abs(
                    game.time.hour * 60
                    + game.time.minute
                    - gtime.hour * 60
                    - gtime.minute
                )
                if gap_min > window.total_seconds() / 60.0:
                    flagged.add(p.id)
                    break
            if p.id in flagged:
                break
    return flagged


def get_season_stats(
    season: Season,
    half: str | None = None,
) -> dict[str, Any]:
    """Compute aggregate statistics for a season, optionally filtered by half.

    Returns:
        {
            "total_games": int,
            "total_task_slots": int,
            "total_assignments": int,
            "fill_rate": float,  # assignments / task_slots
            "open_task_slots": int,  # required slots with no assignment yet
            "open_by_task_type": {TASK_TYPE: int, ...},
            "by_task_type": {TASK_TYPE: {"slots": int, "filled": int}, ...},
            "per_team": {team_name: {"games": int, "assignments": int}, ...},
            "conflict_count": int,  # assignments invalidated by roster/schedule changes
        }
    """
    games = season.games.all()
    if half:
        games = games.filter(half=half)
    total_games = games.count()

    game_ids = games.values_list("pk", flat=True)

    task_slots = Task.objects.filter(game__id__in=game_ids)
    total_task_slots = task_slots.count()

    assignments = TaskAssignment.objects.filter(
        task__game__id__in=game_ids
    ).select_related("player", "player__team", "task")
    total_assignments = assignments.count()

    fill_rate = total_assignments / total_task_slots if total_task_slots > 0 else 0.0

    # Open (unplanned) task slots — optional slots don't count as open.
    open_tasks = list(
        task_slots.filter(optional=False)
        .annotate(num_assignments=Count("assignments"))
        .filter(num_assignments=0)
        .values_list("task_type", flat=True)
    )
    open_by_task_type: dict[str, int] = defaultdict(int)
    for task_type in open_tasks:
        open_by_task_type[task_type] += 1

    by_task_type: dict[str, dict[str, Any]] = {}
    for task_type in TaskType.values:
        slots = Task.objects.filter(game__id__in=game_ids, task_type=task_type).count()
        filled = TaskAssignment.objects.filter(
            task__game__id__in=game_ids, task__task_type=task_type
        ).count()
        by_task_type[task_type] = {"slots": slots, "filled": filled}

    # Per team. ``own_team`` is always the club team the game is for, so the
    # fixture is attributed to that team regardless of home/away.
    def team_for_game(game: Game) -> str:
        return game.own_team.name

    per_team: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"games": 0, "assignments": 0}
    )
    for game in games:
        per_team[team_for_game(game)]["games"] += 1

    for assignment in assignments:
        team_name = assignment.player.team.name
        per_team[team_name]["assignments"] += 1

    # Assignments invalidated by roster/schedule changes, scoped to the same
    # games as the rest of the stats (half filter included).
    conflict_count = len(find_conflicting_assignments(game_ids=list(game_ids)))

    return {
        "total_games": total_games,
        "total_task_slots": total_task_slots,
        "total_assignments": total_assignments,
        "fill_rate": round(fill_rate * 100, 1),
        "open_task_slots": len(open_tasks),
        "open_by_task_type": dict(open_by_task_type),
        "by_task_type": by_task_type,
        "per_team": dict(per_team),
        "conflict_count": conflict_count,
    }


def get_upcoming_assignments(
    player: Player,
    after: date | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Get upcoming task assignments for a player.

    Returns:
        List of dicts with game info and task type.
    """
    from datetime import date as date_type

    if after is None:
        after = date_type.today()

    assignments = (
        player.assignments.select_related("task__game", "task__game__own_team")
        .filter(task__game__date__gte=after)
        .order_by("task__game__date", "task__game__time", "task__task_type")[:limit]
    )

    result = []
    for a in assignments:
        game = a.task.game
        result.append(
            {
                "game_date": game.date.isoformat(),
                "game_time": game.time.strftime("%H:%M"),
                "own_team": game.own_team.name,
                "opponent": game.opponent,
                "court": game.court,
                "task_type": a.task.task_type,
                "slot_number": a.task.slot_number,
            }
        )

    return result


def get_leaderboard(
    season: Season,
    top: int = 10,
    half: str | None = None,
) -> list[dict[str, Any]]:
    """Get leaderboard of players by effective task count.

    Returns:
        List of dicts with player info and stats, sorted by effective_tasks desc.
    """
    players = Player.objects.all().select_related("team")
    leaderboard: list[dict[str, Any]] = []

    for player in players:
        stats = get_player_stats(player, season, half)
        if stats["total_tasks"] == 0:
            continue
        leaderboard.append(
            {
                "player_id": player.id,
                "player_name": player.full_name,
                "team": player.team.name,
                "total_tasks": stats["total_tasks"],
                "effective_tasks": stats["effective_tasks"],
                "away_day_tasks": stats["away_day_tasks"],
                "away_day_bonus": stats["away_day_bonus"],
                "by_type": stats["by_type"],
            }
        )

    leaderboard.sort(key=lambda x: x["effective_tasks"], reverse=True)
    return leaderboard[:top]
