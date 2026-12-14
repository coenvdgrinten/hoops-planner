"""Gym reservation coverage logic.

Computes whether each home game's required time window (game duration plus
before/after margins) is covered by at least one gym reservation, and
identifies surplus time in reservations that can be returned.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from hoops_planner.core.models import Game, GymReservation, Season, SiteConfig


@dataclass(frozen=True)
class GymTiming:
    """The three configurable durations that define a game's required window."""

    duration: timedelta
    margin_before: timedelta
    margin_after: timedelta

    @classmethod
    def from_config(cls) -> "GymTiming":
        config = SiteConfig.load()
        return cls(
            duration=timedelta(minutes=config.gym_game_duration_minutes),
            margin_before=timedelta(minutes=config.gym_margin_before_minutes),
            margin_after=timedelta(minutes=config.gym_margin_after_minutes),
        )


def _to_datetime(d: date, t: time) -> datetime:
    return datetime.combine(d, t)


def _required_window(game: Game, timing: GymTiming) -> tuple[datetime, datetime]:
    """The full gym window a game needs: setup + play + cleanup."""
    start = _to_datetime(game.date, game.time)
    return (
        start - timing.margin_before,
        start + timing.duration + timing.margin_after,
    )


def _is_covered(
    window: tuple[datetime, datetime],
    court: str,
    reservations: list[GymReservation],
) -> bool:
    """True if some single reservation scoped to *court* fully contains *window*."""
    req_start, req_end = window
    return any(
        (r.court == "" or r.court == court)
        and _to_datetime(r.date, r.start_time) <= req_start
        and _to_datetime(r.date, r.end_time) >= req_end
        for r in reservations
    )


def _uncovered_entry(game: Game, window: tuple[datetime, datetime]) -> dict[str, Any]:
    """Build the API dict for a single uncovered game."""
    req_start, req_end = window
    return {
        "game_id": game.id,
        "date": game.date.isoformat(),
        "time": game.time.strftime("%H:%M"),
        "court": game.court or "1",
        "own_team": game.own_team.name,
        "opponent": game.opponent,
        "required_start": req_start.strftime("%H:%M"),
        "required_end": req_end.strftime("%H:%M"),
    }


def _find_uncovered_games(
    games: list[Game],
    reservations: list[GymReservation],
    timing: GymTiming,
) -> list[dict[str, Any]]:
    """Return entries for every home game whose window no reservation covers."""
    uncovered = []
    for game in games:
        window = _required_window(game, timing)
        if not _is_covered(window, game.court or "1", reservations):
            uncovered.append(_uncovered_entry(game, window))
    return uncovered


def get_gym_coverage(season: Season) -> dict[str, Any]:
    """Compute coverage status for all home games in a season.

    Returns a dict with:
    - ``uncovered_games``: list of game dicts whose required window is not
      fully contained in any reservation.
    - ``covered_games``: count of home games that are fully covered.
    - ``total_home_games``: total number of home games.
    - ``surplus``: list of surplus windows per reservation (time blocks with
      no games that could potentially be returned).
    """
    timing = GymTiming.from_config()
    home_games = list(
        Game.objects.filter(
            season=season, game_type=Game.GameType.HOME
        ).order_by("date", "time")
    )
    reservations = list(season.gym_reservations.all())

    uncovered = _find_uncovered_games(home_games, reservations, timing)
    surplus = _compute_surplus(reservations, home_games, timing)

    return {
        "uncovered_games": uncovered,
        "covered_games": len(home_games) - len(uncovered),
        "total_home_games": len(home_games),
        "surplus": surplus,
    }


def _relevant_game_windows(
    res: GymReservation,
    games: list[Game],
    timing: GymTiming,
) -> list[tuple[datetime, datetime]]:
    """Game windows on this reservation's date that consume its court scope."""
    windows = []
    for game in games:
        if game.date != res.date:
            continue
        if res.court not in ("", game.court or "1"):
            continue
        windows.append(_required_window(game, timing))
    return sorted(windows)


def _gap_entry(res: GymReservation, start: datetime, end: datetime) -> dict[str, Any]:
    """Build the API dict for a single surplus gap."""
    return {
        "reservation_id": res.id,
        "date": res.date.isoformat(),
        "court": res.court,
        "start": start.strftime("%H:%M"),
        "end": end.strftime("%H:%M"),
        "minutes": int((end - start).total_seconds() // 60),
    }


def _find_gaps(
    res_start: datetime,
    res_end: datetime,
    game_windows: list[tuple[datetime, datetime]],
    min_gap: timedelta,
) -> list[tuple[datetime, datetime]]:
    """Sweep a reservation's span and return gaps ≥ *min_gap* between game windows."""
    gaps: list[tuple[datetime, datetime]] = []
    cursor = res_start
    for ws, we in game_windows:
        if ws > cursor and (ws - cursor) >= min_gap:
            gaps.append((cursor, ws))
        cursor = max(cursor, we)
    if res_end > cursor and (res_end - cursor) >= min_gap:
        gaps.append((cursor, res_end))
    return gaps


def _compute_surplus(
    reservations: list[GymReservation],
    home_games: list[Game],
    timing: GymTiming,
) -> list[dict[str, Any]]:
    """Find returnable gaps within each reservation.

    A "game window" is [start − margin_before, end + margin_after]. Surplus
    is any contiguous stretch inside a reservation that doesn't overlap any
    game window. Only gaps of at least 30 minutes are reported.

    Court-aware: a half-court reservation is only consumed by games on that
    court; a whole-gym reservation (court="") by all of them.
    """
    min_gap = timedelta(minutes=30)
    result: list[dict[str, Any]] = []

    for res in reservations:
        res_start = _to_datetime(res.date, res.start_time)
        res_end = _to_datetime(res.date, res.end_time)
        game_windows = _relevant_game_windows(res, home_games, timing)

        if not game_windows:
            if res_end - res_start >= min_gap:
                result.append(_gap_entry(res, res_start, res_end))
            continue

        for gap_start, gap_end in _find_gaps(res_start, res_end, game_windows, min_gap):
            result.append(_gap_entry(res, gap_start, gap_end))

    return result
