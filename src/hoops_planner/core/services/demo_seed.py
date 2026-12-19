"""Idempotent demo-data seeder for local development and e2e debugging.

Populates the database with a small, realistic club so you can log in and
click around without importing CSVs by hand:

* a few users with known credentials (plus the ``admin`` account),
* 12 teams spread across mixed age categories,
* a roster of players (including coaches and certified referees),
* one season of scheduled games (built with the same ``import_schedule``
  logic the app uses, so task slots are created identically), and
* a handful of valid task assignments (chosen via the real eligibility rules).

Re-running is safe: users/teams/players are upserted, and the demo season is
rebuilt from scratch (its games, tasks and assignments are replaced). Any
other season you created is left alone.

Run it either way:

* management command:  ``uv run manage.py seed_demo``
* admin API (DEBUG):   ``POST /api/seed/``  (used by the Playwright fixture)
"""

from __future__ import annotations

import datetime as dt

from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token

from hoops_planner.core.models import (
    Game,
    GymReservation,
    Player,
    ScheduleVersion,
    Season,
    TaskAssignment,
    Team,
)
from hoops_planner.core.services.eligibility import get_eligible_players
from hoops_planner.core.services.importers import import_schedule
from hoops_planner.core.services.schedule_versions import save_version

# ---------------------------------------------------------------------------
# Fixed demo identifiers
# ---------------------------------------------------------------------------

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "admin"

# Each demo account's password equals its username.
DEMO_USERS: list[dict[str, str]] = [
    {"username": "planner", "password": "planner", "email": "planner@example.com"},
    {"username": "coach", "password": "coach", "email": "coach@example.com"},
]

# The single season that gets (re)built on every run.
DEMO_SEASONS = ["2025-2026"]

# 12 teams across mixed age categories. Kids teams (X10/X12) use
# parent_responsible so parents fill scorer/timer roles.
TEAMS: list[dict[str, str | bool]] = [
    {"name": "Demo X10-1", "age_category": "X10", "parent_responsible": True},
    {"name": "Demo X10-2", "age_category": "X10", "parent_responsible": True},
    {"name": "Demo X12-1", "age_category": "X12", "parent_responsible": True},
    {"name": "Demo X14-1", "age_category": "X14"},
    {"name": "Demo X14-2", "age_category": "X14"},
    {"name": "Demo X16-1", "age_category": "X16"},
    {"name": "Demo M16-1", "age_category": "M16"},
    {"name": "Demo M18-1", "age_category": "M18"},
    {"name": "Demo M22-1", "age_category": "M22"},
    {"name": "Demo VSE1", "age_category": "VSE"},
    {"name": "Demo VSE2", "age_category": "VSE"},
    {"name": "Demo MSE1", "age_category": "MSE"},
]

# Per-team roster. Each entry: (first_name, last_name, is_coach, cert).
# Adult teams carry certified referees (F / SENIOR) so referee tasks have
# eligible candidates.
ROSTERS: dict[str, list[tuple[str, str, bool, str]]] = {
    "Demo X10-1": [
        ("Michael", "Jordan", True, "NONE"),
        ("LeBron", "James", False, "NONE"),
        ("Stephen", "Curry", False, "NONE"),
        ("Kevin", "Durant", False, "NONE"),
        ("Giannis", "Antetokounmpo", False, "NONE"),
    ],
    "Demo X10-2": [
        ("Magic", "Johnson", True, "NONE"),
        ("Lonzo", "Ball", False, "NONE"),
        ("Anthony", "Davis", False, "NONE"),
        ("Ja", "Morant", False, "NONE"),
        ("Buddy", "Hield", False, "NONE"),
    ],
    "Demo X12-1": [
        ("Kobe", "Bryant", True, "NONE"),
        ("Tim", "Duncan", False, "NONE"),
        ("Dirk", "Nowitzki", False, "NONE"),
        ("Joel", "Embiid", False, "NONE"),
        ("Nikola", "Jokić", False, "NONE"),
    ],
    "Demo X14-1": [
        ("Charles", "Barkley", True, "NONE"),
        ("Luka", "Dončić", False, "NONE"),
        ("Kyrie", "Irving", False, "T1"),
        ("James", "Harden", False, "T1"),
        ("Devin", "Booker", False, "T3"),
    ],
    "Demo X14-2": [
        ("Kawhi", "Leonard", True, "NONE"),
        ("Vince", "Carter", False, "NONE"),
        ("Damian", "Lillard", False, "NONE"),
        ("Bradley", "Beal", False, "T1"),
        ("Domantas", "Sabonis", False, "T4"),
    ],
    "Demo X16-1": [
        ("Sue", "Bird", True, "NONE"),
        ("Breanna", "Stewart", False, "NONE"),
        ("Napheesa", "Collier", False, "NONE"),
        ("A'ja", "Wilson", False, "NONE"),
        ("Sabrina", "Ionescu", False, "F"),
    ],
    "Demo M16-1": [
        ("Larry", "Bird", True, "NONE"),
        ("Manu", "Ginobili", False, "NONE"),
        ("Paul", "Pierce", False, "NONE"),
        ("Diana", "Taurasi", False, "NONE"),
        ("Steve", "Nash", False, "F"),
    ],
    "Demo M18-1": [
        ("Allen", "Iverson", True, "NONE"),
        ("Dwyane", "Wade", False, "NONE"),
        ("Maya", "Moore", False, "NONE"),
        ("Chris", "Paul", False, "NONE"),
        ("Trae", "Young", False, "SENIOR"),
        ("Bam", "Adebayo", False, "F"),
    ],
    "Demo M22-1": [
        ("Shaquille", "O'Neal", True, "NONE"),
        ("Patrick", "Ewing", False, "NONE"),
        ("Alonzo", "Mourning", False, "NONE"),
        ("Reggie", "Miller", False, "NONE"),
        ("Hakeem", "Olajuwon", False, "SENIOR"),
        ("Karl-Anthony", "Towns", False, "F"),
    ],
    "Demo VSE1": [
        ("Elena", "Delle Donne", True, "NONE"),
        ("Jonquel", "Jones", False, "NONE"),
        ("Yao", "Ming", False, "F"),
        ("Candace", "Parker", False, "F"),
        ("Tamika", "Catchings", False, "SENIOR"),
    ],
    "Demo VSE2": [
        ("Sue", "Bird", True, "NONE"),
        ("Napheesa", "Collier", False, "NONE"),
        ("A'ja", "Wilson", False, "F"),
        ("Sabrina", "Ionescu", False, "F"),
        ("Yao", "Ming", False, "SENIOR"),
    ],
    "Demo MSE1": [
        ("Larry", "Bird", True, "NONE"),
        ("Manu", "Ginobili", False, "NONE"),
        ("Paul", "Pierce", False, "SENIOR"),
        ("Diana", "Taurasi", False, "F"),
        ("Tracy", "McGrady", False, "F"),
    ],
}

# Opponent "clubs" used to fill the schedules — deliberately real NBA
# franchises, so demo data never points at an actual basketball club.
OPPONENTS = [
    "Atlanta Hawks",
    "Boston Celtics",
    "Chicago Bulls",
    "Cleveland Cavaliers",
    "Dallas Mavericks",
    "Denver Nuggets",
    "Golden State Warriors",
    "Houston Rockets",
    "Los Angeles Lakers",
    "Memphis Grizzlies",
    "Miami Heat",
    "Milwaukee Bucks",
    "Phoenix Suns",
]

# Match days for the demo season (ISO dates).
SEASON_DATES: dict[str, list[dt.date]] = {
    "2025-2026": [
        dt.date(2025, 10, 4),
        dt.date(2025, 10, 11),
        dt.date(2025, 10, 18),
        dt.date(2025, 11, 1),
        dt.date(2025, 11, 15),
    ],
}

_TIMES = ["13:00", "14:30", "16:00", "17:30"]
_COURTS = ["1", "2"]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def seed_demo_data() -> dict[str, object]:
    """Create/refresh all demo data. Returns a summary of object counts."""
    _ensure_admin()
    _ensure_users()
    _ensure_teams()
    _ensure_players()
    games_created = _ensure_schedules()
    assignments_created = _seed_assignments()
    reservations_created = _seed_gym_reservations()
    versions_created, replacements = _seed_version_examples()
    return {
        "users": User.objects.count(),
        "teams": Team.objects.count(),
        "players": Player.objects.count(),
        "seasons": Season.objects.count(),
        "games": Game.objects.count(),
        "games_created_this_run": games_created,
        "assignments": TaskAssignment.objects.count(),
        "assignments_created_this_run": assignments_created,
        "gym_reservations": GymReservation.objects.count(),
        "gym_reservations_created_this_run": reservations_created,
        "schedule_versions_created_this_run": versions_created,
        "replacement_tasks": replacements,
        "demo_seasons": DEMO_SEASONS,
        "credentials": [
            {"username": u["username"], "password": u["password"]} for u in DEMO_USERS
        ]
        + [{"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD}],
    }


# ---------------------------------------------------------------------------
# Internal steps
# ---------------------------------------------------------------------------


def _ensure_admin() -> None:
    admin, _ = User.objects.get_or_create(
        username=ADMIN_USERNAME,
        defaults={
            "email": "admin@example.com",
            "is_staff": True,
            "is_superuser": True,
            "is_active": True,
        },
    )
    # Always reset the password so re-seeding keeps credentials predictable.
    admin.set_password(ADMIN_PASSWORD)
    admin.is_staff = True
    admin.is_superuser = True
    admin.is_active = True
    admin.save()
    Token.objects.get_or_create(user=admin)


def _ensure_users() -> None:
    for spec in DEMO_USERS:
        user, _ = User.objects.get_or_create(
            username=spec["username"],
            defaults={"email": spec["email"], "is_active": True},
        )
        # Always reset the password so re-seeding keeps credentials predictable.
        user.set_password(spec["password"])
        user.is_active = True
        user.save()
        Token.objects.get_or_create(user=user)


def _ensure_teams() -> None:
    for spec in TEAMS:
        team, _ = Team.objects.get_or_create(
            name=spec["name"],
            defaults={
                "age_category": spec["age_category"],
                "required_referees": 2,
                "optional_referees": 0,
                "require_scorer": True,
                "require_timer": True,
                "requires_24_second_operator": False,
                "parent_responsible": spec.get("parent_responsible", False),
            },
        )
        # Keep staffing settings stable across runs.
        updates = {
            "age_category": spec["age_category"],
            "required_referees": 2,
            "require_scorer": True,
            "require_timer": True,
            "parent_responsible": spec.get("parent_responsible", False),
        }
        changed = any(getattr(team, k) != v for k, v in updates.items())
        if changed:
            for k, v in updates.items():
                setattr(team, k, v)
            team.save(update_fields=list(updates))


def _ensure_players() -> None:
    for team_spec in TEAMS:
        team = Team.objects.get(name=team_spec["name"])
        for first, last, is_coach, cert in ROSTERS.get(team.name, []):
            Player.objects.update_or_create(
                first_name=first,
                last_name=last,
                team=team,
                defaults={"is_coach": is_coach, "referee_certification": cert},
            )


def _build_schedule_csv(season_name: str) -> str:
    """Build a schedule CSV for a season from its match days."""
    dates = SEASON_DATES[season_name]
    team_names = [t["name"] for t in TEAMS]
    lines = ["date,time,court,home_team,away_team,game_type,half"]
    idx = 0
    for day in dates:
        # Club season split: Sep–Dec is the first half, Jan–Aug the second.
        half = "1" if day.month in (9, 10, 11, 12) else "2"
        for time_slot in _TIMES:
            for court in _COURTS:
                own_team = team_names[idx % len(team_names)]
                opponent = OPPONENTS[idx % len(OPPONENTS)]
                # Sprinkle in some away games so the Availability view has data.
                game_type = "AWAY" if idx % 5 == 3 else "HOME"
                lines.append(
                    f"{day.isoformat()},{time_slot},{court},"
                    f"{own_team},{opponent},{game_type},{half}"
                )
                idx += 1
    return "\n".join(lines) + "\n"


def _ensure_schedules() -> int:
    """(Re)build the demo seasons. Returns number of games created."""
    total_created = 0
    for season_name in DEMO_SEASONS:
        csv_text = _build_schedule_csv(season_name)
        result = import_schedule(csv_text, season_name, replace=True)
        total_created += result["games_created"]
    return total_created


def _seed_assignments(max_games: int = 10) -> int:
    """Fill task slots for the first season's earliest games.

    Uses the real eligibility rules so every assignment is valid, and stops
    gracefully when no eligible player remains for a slot.
    """
    season = Season.objects.filter(name=DEMO_SEASONS[0]).first()
    if season is None:
        return 0

    count = 0
    games = list(season.games.order_by("date", "time", "court")[:max_games])
    for game in games:
        for task in game.tasks.all():
            eligible = get_eligible_players(task)
            if not eligible:
                continue
            TaskAssignment.objects.get_or_create(task=task, player=eligible[0])
            count += 1
    return count


def _seed_gym_reservations() -> int:
    """Seed gym reservations that exercise every Gym-panel state.

    With the default site settings (90 min game, 30 min before-margin,
    15 min after-margin) each time slot needs this window:

        13:00 -> 12:30-14:45     16:00 -> 15:30-17:45
        14:30 -> 14:00-16:15     17:30 -> 17:00-19:15

    We create five distinct situations so the UI can be checked at a glance:

    * Oct 4   fully covered  - one block spans the whole day (plus surplus).
    * Oct 11  midday only    - a short block covers just the 14:30 game; the
              13:00 and 17:30 games are left uncovered on both sides.
    * Oct 18  partly reserved - a morning block covers the 13:00 and 14:30
              games only; the 16:00 and 17:30 games are left uncovered.
    * Nov 1   gap in the middle - the 14:30 and 16:00 games are removed so
              only 13:00 and 17:30 remain; a wide reservation (12:30-19:15)
              shows a visible unused gap between the two game windows.
    * Nov 15  no reservation at all (fully uncovered).
    """
    season = Season.objects.filter(name=DEMO_SEASONS[0]).first()
    if season is None:
        return 0

    # Rebuild from scratch so re-seeding stays deterministic.
    GymReservation.objects.filter(season=season).delete()

    # --- Gap demo: remove mid-day games on Nov 1 so only 13:00 & 17:30 remain
    gap_date = dt.date(2025, 11, 1)
    Game.objects.filter(
        season=season,
        date=gap_date,
        game_type="HOME",
        time__in=[dt.time(14, 30), dt.time(16, 0)],
    ).delete()

    specs: list[dict[str, object]] = [
        {
            "date": dt.date(2025, 10, 4),
            "start_time": dt.time(12, 30),
            "end_time": dt.time(20, 0),
            "note": "Full day booking",
        },
        {
            "date": dt.date(2025, 10, 11),
            "start_time": dt.time(14, 0),
            "end_time": dt.time(16, 15),
            "note": "Midday block only",
        },
        {
            "date": dt.date(2025, 10, 18),
            "start_time": dt.time(12, 30),
            "end_time": dt.time(16, 15),
            "note": "Morning block only",
        },
        {
            "date": gap_date,
            "start_time": dt.time(12, 30),
            "end_time": dt.time(19, 15),
            "note": "Split booking (morning + evening)",
        },
    ]

    count = 0
    for spec in specs:
        GymReservation.objects.create(season=season, **spec)
        count += 1
    return count


def _seed_version_examples() -> tuple[int, int]:
    """Seed schedule versions and one replacement flag.

    Gives the version browser and the replacement flow ready-made demo data:

    * v1 “Initial schedule” snapshots the board right after seeding.
    * One unassigned task from the LAST game of the season (outside the
      assignment-seeding window, so it has no players yet) is flagged as
      needing a replacement.
    * v2 “Replacement requested” captures the distributed state.

    Rebuilds deterministically: previous versions of the demo season are
    deleted first so both runs always report two fresh numbers.
    Returns ``(versions_created, replacement_tasks)``.
    """
    season = Season.objects.filter(name=DEMO_SEASONS[0]).first()
    if season is None:
        return 0, 0

    ScheduleVersion.objects.filter(season=season).delete()

    created = 0
    result = save_version(season, note="Initial schedule")
    created += int(result.saved)

    # Flag exactly one empty-but-needs-replacement task: the first slot of
    # the chronologically last game of the season.
    last_game = (
        Game.objects.filter(season=season).order_by("-date", "-time", "-court").first()
    )
    replacements = 0
    if last_game is not None:
        task = last_game.tasks.order_by("id").first()
        if task is not None and not task.assignments.exists():
            task.needs_replacement = True
            task.save(update_fields=["needs_replacement"])
            replacements = 1

    result = save_version(season, note="Replacement requested")
    created += int(result.saved)
    return created, replacements
