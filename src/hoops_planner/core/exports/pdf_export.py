import os
from collections import namedtuple
from datetime import date as date_type
from datetime import time as time_type
from html import escape
from pathlib import Path
from typing import Literal, NamedTuple

from django.conf import settings
from django.db.models import Count, QuerySet
from weasyprint import HTML
from weasyprint.text.fonts import FontConfiguration
from weasyprint.urls import URLFetcher, URLFetcherResponse

from hoops_planner.core.models import (
    Game,
    Player,
    Season,
    SiteConfig,
    Task,
    TaskAssignment,
    TaskType,
    Team,
)
from hoops_planner.core.services.eligibility import AGE_CATEGORY_ORDER


def _team_age_key(team: Team) -> tuple[int, str]:
    """Sort key ordering teams by ascending age, then name.

    Reuses ``AGE_CATEGORY_ORDER`` (youngest first) so the PDF matches the
    app's canonical age ordering; unknown categories sort last.
    """
    try:
        idx = AGE_CATEGORY_ORDER.index(team.age_category)
    except ValueError:
        idx = len(AGE_CATEGORY_ORDER)
    return (idx, team.name)


TASK_LABELS: dict[TaskType, str] = {
    TaskType.REFEREE: "Referee",
    TaskType.SCORER: "Scorer",
    TaskType.TIMER: "Timer",
    TaskType.SECOND_24_OPERATOR: "24-sec Operator",
}

# BASE_DIR is src/; media/ lives one level up at the project root.
LOGO_PATH = Path(settings.BASE_DIR).parent / "media" / "assets" / "club-logo.png"

CSS_STYLES: str = (Path(__file__).parent / "pdf_styles.css").read_text()

AssignmentEntry = namedtuple(
    "AssignmentEntry", ["name", "team", "is_away_day", "task_id"]
)


class SeasonGame(NamedTuple):
    """One game of a season: its id and the club team it is for."""

    game_id: int
    own_team_id: int


SeasonGamesByDate = dict[date_type, list[SeasonGame]]


def _escape(value: str) -> str:
    """Escape user data for HTML *text* content.

    Text nodes only need ``&``, ``<`` and ``>`` escaped — quotes matter
    inside attribute values, and no interpolated data lands in an
    attribute in this module. Keeping apostrophes literal matters because
    club and opponent names commonly contain them (e.g. "Achilles '71").
    """
    return escape(value, quote=False)


def _season_games_by_date(season: Season) -> SeasonGamesByDate:
    """Map each date of the season to that day's games."""
    games_by_date: SeasonGamesByDate = {}
    for game_id, own_team_id, game_date in Game.objects.filter(
        season=season
    ).values_list("id", "own_team_id", "date"):
        games_by_date.setdefault(game_date, []).append(SeasonGame(game_id, own_team_id))
    return games_by_date


def _build_assignment_lookup(
    tasks: list[Task],
    assignments: list[TaskAssignment],
    games_by_date: SeasonGamesByDate,
) -> dict[tuple[int, str], list[AssignmentEntry]]:
    """Map (game_id, task_type) → list of assigned players with display info."""
    assignments_by_task = _index_assignments_by_task(assignments)

    assigned: dict[tuple[int, str], list[AssignmentEntry]] = {}
    for task in tasks:
        for assignment in assignments_by_task.get(task.id, []):
            name = _display_name(task, assignment)
            is_away_day = _is_away_day(task, assignment, games_by_date)
            assigned.setdefault((task.game.id, task.task_type), []).append(
                AssignmentEntry(name, assignment.player.team.name, is_away_day, task.id)
            )

    return assigned


def _index_assignments_by_task(
    assignments: list[TaskAssignment],
) -> dict[int, list[TaskAssignment]]:
    """Index assignments by task id for O(1) lookup."""
    indexed: dict[int, list[TaskAssignment]] = {}
    for assignment in assignments:
        indexed.setdefault(assignment.task_id, []).append(assignment)
    return indexed


def _display_name(task: Task, assignment: TaskAssignment) -> str:
    """The player's name for the schedule table.

    Prefixed with "Ouder van" when the player is a member or coach of the
    task's own team and that team is ``parent_responsible`` — the situation
    where a parent fills the scorer/timer slot for their kid's team.

    Examples::

        # John plays for "Vido X14-1" (no parent_responsible), scorer task:
        "John Doe"

        # Sara is a member of "Vido X10-1" (parent_responsible=True),
        # scorer task on that team's game:
        "Ouder van Sara Janssen"
    """
    if task.task_type in (TaskType.SCORER, TaskType.TIMER):
        own_team = task.game.own_team
        if own_team.parent_responsible and own_team in assignment.player.all_teams:
            return f"Ouder van {assignment.player.full_name}"
    return assignment.player.full_name


def _is_away_day(
    task: Task,
    assignment: TaskAssignment,
    games_by_date: SeasonGamesByDate,
) -> bool:
    """True when the assignment counts as an away day (2× multiplier).

    Away day = the player's team is NOT the own_team of this game, and has
    no game at all on the same date — i.e. the player travels for this task
    instead of already being at the gym for their own team's game.
    """
    player_team = assignment.player.team
    if player_team is None:
        return False
    game = task.game
    if game.own_team_id == player_team.id:
        return False
    team_games_on_date = [
        game_id
        for game_id, team_id in games_by_date.get(game.date, [])
        if team_id == player_team.id
    ]
    return not team_games_on_date


def export_schedule_pdf(
    season: Season,
    half: Literal["1", "2"] | None = None,
    game_ids: list[int] | None = None,
    full_season_stats: bool = False,
) -> bytes:
    """Generate a compact, date-grouped PDF of the task schedule.

    ``half`` ("1"/"2") or ``game_ids`` (explicit selection) restrict which
    games are rendered (issue #9); absent means the whole season.
    ``full_season_stats`` opts the summary sections into season-wide totals
    even when the rendered games are scoped.
    """
    html_content = _build_html(
        season, half=half, game_ids=game_ids, full_season_stats=full_season_stats
    )
    html = HTML(string=html_content, base_url=_site_base_url())
    pdf_bytes = html.write_pdf(
        font_config=FontConfiguration(),
        url_fetcher=NoFetchURLFetcher(),
        uncompressed_pdf=True,
    )
    if pdf_bytes is None:
        raise RuntimeError("WeasyPrint produced no PDF output")
    return pdf_bytes


class NoFetchURLFetcher(URLFetcher):
    """URL fetcher that returns empty responses for external URLs,
    preventing WeasyPrint from stripping links it can't fetch."""

    def fetch(self, url, headers=None):
        if url.startswith("http"):
            return URLFetcherResponse(url, body=b"", status=200)
        return super().fetch(url, headers)


def _build_html(
    season: Season,
    half: Literal["1", "2"] | None = None,
    game_ids: list[int] | None = None,
    full_season_stats: bool = False,
) -> str:
    """Build the HTML content for the PDF.

    ``half`` / ``game_ids`` scope which games are rendered (issue #9);
    ``full_season_stats`` makes the summary sections cover the whole season
    even when the rendered games are scoped.
    """
    games = _scoped_games(season, half, game_ids)
    by_date = _group_games_by_date(games)
    tasks = _load_tasks(games)
    assignments = _load_assignments(tasks)
    games_by_date = _season_games_by_date(season)
    assigned = _build_assignment_lookup(tasks, assignments, games_by_date)
    max_referees, has_24sec = _analyze_task_layout(tasks)
    headers = _build_table_headers(max_referees, has_24sec)

    html_parts = [
        "<!DOCTYPE html>",
        "<html>",
        "<head>",
        f"<style>{CSS_STYLES}</style>",
        "</head>",
        "<body>",
        _build_header_html(season, half, game_ids),
    ]

    html_parts.extend(
        _build_day_tables(by_date, headers, assigned, max_referees, has_24sec)
    )
    html_parts.append(_build_legend_html())
    html_parts.extend(
        _build_summary_html(season, games, games_by_date, full_season_stats)
    )
    html_parts.append(_build_footer_html())
    html_parts.extend(["</body>", "</html>"])

    return "\n".join(html_parts)


def _scoped_games(
    season: Season,
    half: Literal["1", "2"] | None,
    game_ids: list[int] | None,
) -> list[Game]:
    """The season's games in export order, restricted by ``half``/``game_ids``."""
    games_qs = season.games.all().order_by("half", "date", "time", "court")
    if game_ids is not None:
        games_qs = games_qs.filter(pk__in=game_ids)
    elif half:
        games_qs = games_qs.filter(half=half)
    return list(games_qs)


def _group_games_by_date(games: list[Game]) -> dict[date_type, list[Game]]:
    """Group games by date for the per-day table layout."""
    by_date: dict[date_type, list[Game]] = {}
    for game in games:
        by_date.setdefault(game.date, []).append(game)
    return by_date


def _load_tasks(games: list[Game]) -> list[Task]:
    """Load all tasks for the given games, ordered for display."""
    game_ids = [g.id for g in games]
    return list(
        Task.objects.filter(game__id__in=game_ids).order_by(
            "game", "task_type", "slot_number"
        )
    )


def _load_assignments(tasks: list[Task]) -> list[TaskAssignment]:
    """Load all assignments for the given tasks, with player/team prefetched."""
    task_ids = [t.id for t in tasks]
    return list(
        TaskAssignment.objects.filter(task__id__in=task_ids).select_related(
            "player", "player__team"
        )
    )


def _analyze_task_layout(tasks: list[Task]) -> tuple[int, bool]:
    """Analyze the task layout: (max_referees, has_24sec_operator)."""
    max_referees = 0
    for t in tasks:
        if t.task_type == TaskType.REFEREE:
            max_referees = max(max_referees, t.slot_number)
    max_referees = max(max_referees, 2)
    has_24sec = any(t.task_type == TaskType.SECOND_24_OPERATOR for t in tasks)
    return max_referees, has_24sec


def _build_table_headers(max_referees: int, has_24sec: bool) -> list[str]:
    """Build the column headers for the schedule table."""
    headers = ["Datum", "Tijd", "Thuis", "Uit", "Locatie"]
    for i in range(1, max_referees + 1):
        suffix = f" #{i}" if i > 1 else ""
        headers.append(f"Scheidsr{suffix}")
        headers.append("Team")
    headers.extend(["Scorer", "Team", "Timer", "Team"])
    if has_24sec:
        headers.extend(["24 sec", "Team"])
    return headers


def _build_header_html(
    season: Season,
    half: Literal["1", "2"] | None,
    game_ids: list[int] | None,
) -> str:
    """Build the document header: logo, club name, title."""
    logo_html = ""
    if os.path.exists(LOGO_PATH):
        logo_url = f"file://{LOGO_PATH.absolute()}"
        logo_html = f'<img src="{logo_url}" class="logo" alt="Logo">'

    club_name = SiteConfig.load().club_name
    club_html = (
        f'<span class="club-name">{_escape(club_name)}</span>' if club_name else ""
    )

    return (
        f'<div class="header">{logo_html}{club_html}'
        f'<span class="title">'
        f"{_escape(_build_title(season, half, game_ids))}</span></div>"
    )


def _build_title(
    season: Season,
    half: Literal["1", "2"] | None,
    game_ids: list[int] | None,
) -> str:
    """The document title: "Task Schedule — <season>", with a scope note.

    A scoped document states its scope in the title so a distributed file
    is self-describing (issue #9) — the filename alone can't say whether
    the PDF covers a half or a hand-picked selection.

    Examples::

        # whole season
        "Task Schedule — 2025-2026"

        # ?half=1
        "Task Schedule — 2025-2026 (First Half)"

        # ?game_ids=3,7
        "Task Schedule — 2025-2026 (Custom Selection)"
    """
    half_label = {"1": "First Half", "2": "Second Half"}.get(half or "")
    scope_label = half_label or ("Custom Selection" if game_ids is not None else "")
    return f"Task Schedule — {season.name}" + (
        f" ({scope_label})" if scope_label else ""
    )


def _build_day_tables(
    by_date: dict[date_type, list[Game]],
    headers: list[str],
    assigned: dict[tuple[int, str], list[AssignmentEntry]],
    max_referees: int,
    has_24sec: bool,
) -> list[str]:
    """Build one table per day, with setup/teardown rows."""
    html_parts = []
    header_cells = "".join(f"<th>{h}</th>" for h in headers)

    for game_date in sorted(by_date.keys()):
        date_str = game_date.strftime("%d-%m-%Y")
        html_parts.append('<table class="day-table">')
        html_parts.append(f"<thead><tr>{header_cells}</tr></thead>")
        html_parts.append("<tbody>")
        html_parts.append(f'<tr class="date-row"><td colspan="2">{date_str}</td>')
        for _ in range(2, len(headers)):
            html_parts.append("<td></td>")
        html_parts.append("</tr>")

        day_games = by_date[game_date]
        # Gym setup starts 30 minutes before the day's first game.
        setup_time = _subtract_minutes(day_games[0].time, 30)
        html_parts.append(
            f'<tr class="setup-row">'
            f"{_build_setup_row_html(setup_time, 'Opbouwen zaal', len(headers) - 2)}"
            f"</tr>"
        )

        for game in day_games:
            row = _build_game_row_html(game, assigned, max_referees, has_24sec)
            html_parts.append(f"<tr>{row}</tr>")

        # Teardown is anchored to the last game's start (not its end) so
        # clearing begins as the final game is underway.
        cleanup_time = day_games[-1].time
        html_parts.append(
            f'<tr class="setup-row">'
            f"{_build_setup_row_html(cleanup_time, 'Afbouwen zaal', len(headers) - 2)}"
            f"</tr>"
        )

        html_parts.extend(["</tbody>", "</table>"])

    return html_parts


def _subtract_minutes(t: time_type, minutes: int) -> time_type:
    """Subtract minutes from a time, handling hour rollover."""
    total_minutes = t.hour * 60 + t.minute - minutes
    if total_minutes < 0:
        total_minutes += 24 * 60
    return time_type((total_minutes // 60) % 24, total_minutes % 60)


def _build_legend_html() -> str:
    """Build the legend box explaining color coding."""
    legend_items = (
        ("swatch-red", "Away day (counts 2\u00d7)"),
        ("swatch-pink", "Unfilled slot"),
        ("swatch-parent", '"Ouder van" = parent'),
    )
    items_html = "".join(
        f'<span class="item"><span class="swatch {cls}"></span> {txt}</span>'
        for cls, txt in legend_items
    )
    return f'<div class="legend-box">{items_html}</div>'


def _build_summary_html(
    season: Season,
    games: list[Game],
    games_by_date: SeasonGamesByDate,
    full_season_stats: bool,
) -> list[str]:
    """Build the team and player summary sections."""
    # Summaries follow the export scope by default; ``full_season_stats``
    # opts into season-wide totals (issue #9).
    if full_season_stats:
        stats_games = season.games.all()
    else:
        stats_games = Game.objects.filter(id__in=[g.id for g in games])

    team_summary_html = _build_team_summary_html(stats_games)
    summary_html = _build_player_summary_html(stats_games, games_by_date)

    html_parts = []
    # Only force a page break when there is something to break to — a sparse
    # scope can leave both summaries empty, which must not yield a trailing
    # blank page.
    if team_summary_html or summary_html:
        html_parts.append('<div style="page-break-before: always"></div>')
    if team_summary_html:
        html_parts.append(team_summary_html)
    if summary_html:
        html_parts.append(summary_html)
    return html_parts


def _build_footer_html() -> str:
    """Build the document footer."""
    return (
        f'<div class="footer">Generated on {date_type.today().strftime("%Y-%m-%d")} '
        f'• <a href="https://github.com/coenvdgrinten/hoops-planner">'
        f"Hoops Planner</a></div>"
    )


def _site_base_url() -> str:
    """The public site base URL used for links inside exported documents."""
    return getattr(settings, "SITE_URL", "http://localhost:5173")


def _build_game_row_html(
    game: Game,
    assigned: dict[tuple[int, str], list[AssignmentEntry]],
    max_referees: int,
    has_24sec: bool,
) -> str:
    """Build a single HTML row for a game.

    Thuis/Uit reflect the actual home/away of the fixture: ``own_team`` is
    always the club team, so for away games the opponent is listed at home.
    """
    time_str = game.time.strftime("%H:%M")
    if game.game_type == Game.GameType.HOME:
        home = game.own_team.name
        away = game.opponent
    else:
        home = game.opponent
        away = game.own_team.name

    cells = [
        '<td class="center"></td>',
        f'<td class="time">{_escape(time_str)}</td>',
        f'<td class="bold">{_escape(home)}</td>',
        f"<td>{_escape(away)}</td>",
        f'<td class="center">{_escape(game.location or "Den Ekkerman")}</td>',
    ]

    cells.extend(_slot_cells(game, assigned, TaskType.REFEREE, max_referees))
    cells.extend(_slot_cells(game, assigned, TaskType.SCORER))
    cells.extend(_slot_cells(game, assigned, TaskType.TIMER))
    if has_24sec:
        cells.extend(_slot_cells(game, assigned, TaskType.SECOND_24_OPERATOR))

    return "".join(cells)


def _slot_cells(
    game: Game,
    assigned: dict[tuple[int, str], list[AssignmentEntry]],
    task_type: TaskType,
    slots: int = 1,
) -> list[str]:
    """The cells for one task type's columns, filled slots first.

    Referee columns render up to ``max_referees`` slots; other task types
    render a single slot. A filled slot is a name + team cell pair; an
    unfilled slot is a placeholder dash.
    """
    entries = assigned.get((game.id, task_type), [])
    cells: list[str] = []
    for slot_index in range(1, slots + 1):
        if slot_index <= len(entries):
            cells.extend(_filled_slot_cells(game.id, entries[slot_index - 1]))
        else:
            cells.append('<td class="unassigned">—</td>')
            cells.append("<td></td>")
    return cells


def _filled_slot_cells(game_id: int, entry: AssignmentEntry) -> list[str]:
    """The name + team cells for one filled task slot.

    The name gets away-day styling when the player travels for this task,
    parent styling when the name carries the "Ouder van" prefix, and a
    Calendar link that deep-links into the task-specific ICS export.
    """
    name, team, is_away, task_id = entry
    away_cls = " away-day" if is_away else ""
    name_cls = "center" + away_cls
    if name.startswith("Ouder van"):
        name_cls += " parent"
    ics_url = f"{_site_base_url()}/api/game_ics/?game_id={game_id}&task_id={task_id}"
    return [
        f'<td class="{name_cls}">{_escape(name)} '
        f'<a href="{ics_url}" class="calendar-link">Calendar</a></td>',
        f'<td class="team{away_cls}">{_escape(team)}</td>',
    ]


def _build_setup_row_html(time: time_type, label: str, col_count: int) -> str:
    """Build a gym setup/teardown row (not tied to a specific game).

    ``col_count`` is the number of columns the label spans after the Datum
    and Tijd cells (i.e. ``len(headers) - 2``).
    """
    cells = [
        '<td class="center"></td>',
        f'<td class="time">{time.strftime("%H:%M")}</td>',
        f'<td class="setup-label" colspan="{col_count}">{label}</td>',
    ]
    return "".join(cells)


def _build_team_summary_html(games: QuerySet[Game]) -> str:
    """Build a per-team total task count section.

    Mirrors the team total-tasks badge in the UI: how many tasks each team's
    members have been assigned this season, giving context for fair
    distribution across differently-sized teams. Also shows the average tasks
    per member.

    ``games`` scopes which games' assignments are counted (issue #9).
    Member counts stay roster-wide, so "Avg/Member" reads as the scoped load
    per full-time member.
    """
    game_ids = games.values_list("pk", flat=True)
    counts = {
        tid: n
        for tid, n in (
            TaskAssignment.objects.filter(task__game__id__in=game_ids)
            .values("player__team_id")
            .annotate(n=Count("id"))
            .values_list("player__team_id", "n")
        )
    }
    if not counts:
        return ""

    member_counts = {
        tid: n
        for tid, n in (
            Player.objects.filter(team_id__in=counts.keys())
            .values("team_id")
            .annotate(n=Count("id"))
            .values_list("team_id", "n")
        )
    }

    teams = sorted(Team.objects.filter(id__in=counts.keys()), key=_team_age_key)
    rows = []
    for team in teams:
        total = counts[team.id]
        members = member_counts.get(team.id, 0)
        avg = f"{total / members:.1f}" if members else "—"
        rows.append(
            f"<tr><td>{_escape(team.name)}</td><td>{total}</td>"
            f"<td>{members}</td><td>{avg}</td></tr>"
        )

    html_parts = [
        '<div class="summary-title">Team Summary</div>',
        '<table class="summary-table">',
        "<thead>",
        "<tr>",
        "<th>Team</th>",
        "<th>Total Tasks</th>",
        "<th>Members</th>",
        "<th>Avg/Member</th>",
        "</tr>",
        "</thead>",
        "<tbody>",
    ]
    html_parts.extend(rows)
    html_parts.extend(["</tbody>", "</table>"])
    return "\n".join(html_parts)


def _build_player_summary_html(
    games: QuerySet[Game], games_by_date: SeasonGamesByDate
) -> str:
    """Build player summary HTML sections, grouped by team.

    Instead of one flat alphabetical list, players are split into a section
    per team so each team's member statistics sit together. All teams share
    one continuous table, each introduced by a full-width separator row
    instead of repeated column headers, so the summary stays compact and
    flows cleanly across pages. Includes an "Eff." column showing the
    effective task count (2× when the player's team has no game that day),
    matching the app's fairness logic (see ``statistics.get_player_stats``).

    ``games`` scopes which games' assignments are counted (issue #9);
    players with no assignments in scope simply don't appear — every number
    refers to what is visible. ``games_by_date`` covers the WHOLE season
    (not the scoped games), since the 2× multiplier depends only on
    same-date games.
    """
    game_ids = games.values_list("pk", flat=True)
    assignments = TaskAssignment.objects.filter(
        task__game__id__in=game_ids
    ).select_related("player", "player__team", "task__game")

    teams_by_date = {
        d: {team_id for _, team_id in entries} for d, entries in games_by_date.items()
    }

    player_team_ids: dict[int, set[int]] = {}
    for p in Player.objects.all().prefetch_related("coached_teams"):
        player_team_ids[p.id] = {p.team_id} | {t.id for t in p.coached_teams.all()}

    player_counts: dict[tuple[int, str], dict[str, int]] = {}
    player_effective: dict[tuple[int, str], float] = {}
    for a in assignments:
        key = (a.player.team_id, a.player.full_name)
        task_label = TASK_LABELS.get(a.task.task_type, a.task.task_type)
        counts = player_counts.setdefault(key, {})
        counts[task_label] = counts.get(task_label, 0) + 1

        game_date = a.task.game.date
        my_teams = player_team_ids.get(a.player.id, {a.player.team_id})
        mult = 1 if my_teams & teams_by_date.get(game_date, set()) else 2
        player_effective[key] = player_effective.get(key, 0) + mult * a.task.multiplier

    if not player_counts:
        return ""

    by_team: dict[int, list[tuple[str, dict[str, int]]]] = {}
    for (team_id, name), counts in player_counts.items():
        by_team.setdefault(team_id, []).append((name, counts))

    teams = sorted(Team.objects.filter(id__in=by_team.keys()), key=_team_age_key)
    labels = list(TASK_LABELS.values())
    col_count = len(labels) + 3  # Player + Total + Eff.

    html_parts = ['<div class="summary-title">Player Summary</div>']
    html_parts.append('<table class="summary-table">')
    html_parts.append("<thead><tr><th>Player</th>")
    for label in labels:
        html_parts.append(f"<th>{label}</th>")
    html_parts.append("<th>Total</th><th>Eff.</th></tr></thead><tbody>")
    for team in teams:
        members = sorted(by_team[team.id], key=lambda x: x[0].lower())
        html_parts.append(
            f'<tr class="team-row"><td colspan="{col_count}">'
            f"{_escape(team.name)}</td></tr>"
        )
        for name, counts in members:
            cells = [f"<td>{_escape(name)}</td>"]
            total = 0
            for label in labels:
                count = counts.get(label, 0)
                total += count
                cells.append(f"<td>{count}</td>")
            eff = player_effective.get((team.id, name), float(total))
            eff_display = int(eff) if eff == int(eff) else f"{eff:.1f}"
            cells.append(f"<td>{total}</td>")
            cells.append(f"<td>{eff_display}</td>")
            html_parts.append(f"<tr>{''.join(cells)}</tr>")
    html_parts.extend(["</tbody>", "</table>"])

    return "\n".join(html_parts)
