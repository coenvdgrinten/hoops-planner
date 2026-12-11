"""API views for Hoops Planner."""

from typing import Literal

from django.conf import settings
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response

from hoops_planner.core import statistics as stats_logic
from hoops_planner.core import suggestions as suggestion_logic
from hoops_planner.core.calendar_export import export_schedule_ics
from hoops_planner.core.csv_export import export_members_csv, export_schedule_csv
from hoops_planner.core.demo_seed import seed_demo_data
from hoops_planner.core.eligibility import (
    find_conflicting_assignments,
    find_conflicts_for_game,
    get_eligible_players_with_indicator,
)
from hoops_planner.core.gym_coverage import get_gym_coverage
from hoops_planner.core.importers import import_members, import_schedule
from hoops_planner.core.models import (
    Game,
    GymReservation,
    Player,
    ScheduleVersion,
    Season,
    SiteConfig,
    Task,
    TaskAssignment,
    Team,
)
from hoops_planner.core.pdf_export import export_schedule_pdf
from hoops_planner.core.schedule_diff import diff_schedules
from hoops_planner.core.schedule_versions import (
    SaveVersionResult,
    build_payload,
    is_current,
    save_version,
)
from hoops_planner.core.serializers import (
    GameSerializer,
    GymReservationSerializer,
    PlayerSerializer,
    SeasonSerializer,
    TaskAssignmentSerializer,
    TaskSerializer,
    TaskWithAssignmentsSerializer,
    TeamSerializer,
)


def _maybe_save_version(
    request,
    season: Season,
    artifact: bytes | None = None,
    artifact_format: str = "",
) -> SaveVersionResult | None:
    """Capture a schedule snapshot when the export asked for one (issue #3).

    Reads ``save_version`` (truthy flag) and ``note`` from the query string.
    Returns the save result (saved or dedupe-skipped), or None when no
    snapshot was requested. ``artifact`` carries the exact document bytes so
    later downloads are byte-for-byte identical (issue #6).
    """
    if not request.query_params.get("save_version"):
        return None
    note = request.query_params.get("note", "")
    return save_version(
        season, note, artifact=artifact, artifact_format=artifact_format
    )


def _resolve_version_payload(season: Season, ref) -> dict:
    """Resolve a compare reference to a canonical schedule payload.

    ``"live"`` yields a freshly built payload of the current schedule; ``"vN"``
    yields the stored payload of saved version N. Anything else is rejected.
    """
    if ref == "live":
        return build_payload(season)
    if isinstance(ref, str) and ref.startswith("v") and ref[1:].isdigit():
        number = int(ref[1:])
        try:
            return season.versions.get(number=number).payload
        except ScheduleVersion.DoesNotExist:
            raise ValidationError(
                {"detail": f"Schedule version v{number} not found."}
            ) from None
    raise ValidationError({"detail": f"Invalid version reference: {ref!r}."})


def _parse_export_scope(
    request,
) -> tuple[Literal["1", "2"] | None, list[int] | None]:
    """Parse and validate the optional ``half`` / ``game_ids`` query params.

    Returns ``(half, game_ids)`` — each ``None`` when absent (whole season).
    An invalid value is a 400: unlike the stats endpoints (where an unknown
    half just yields empty numbers), an invalid scope here would render an
    empty document (issue #9).
    """
    half = request.query_params.get("half")
    raw_ids = request.query_params.get("game_ids")
    if half is not None and raw_ids is not None:
        raise ValidationError(
            {"detail": "Provide either 'half' or 'game_ids', not both."}
        )
    if half is not None:
        if half not in ("1", "2"):
            raise ValidationError({"half": 'Must be "1" or "2".'})
        return half, None
    if raw_ids is not None:
        try:
            ids = [int(part) for part in raw_ids.split(",") if part.strip()]
        except ValueError as err:
            raise ValidationError(
                {"game_ids": "Must be a comma-separated list of integers."}
            ) from err
        if not ids:
            raise ValidationError({"game_ids": "Provide at least one game id."})
        return None, ids
    return None, None


def _validate_game_ids(season: Season, game_ids: list[int]) -> None:
    """Reject game ids that don't belong to this season (issue #9)."""
    found = season.games.filter(pk__in=set(game_ids)).count()
    if found != len(set(game_ids)):
        raise ValidationError(
            {"game_ids": "All game ids must belong to this season."}
        )


def _export_filename(
    season_name: str, version: SaveVersionResult | None, ext: str
) -> str:
    """Download filename; gains a ``_vN`` suffix when a new version was saved."""
    suffix = f"_v{version.version_number}" if version and version.saved else ""
    return f"schedule_{season_name}{suffix}.{ext}"


def _add_version_headers(
    headers: dict[str, str], version: SaveVersionResult | None
) -> None:
    """Report the snapshot outcome so the UI can toast it (issue #3).

    The download itself stays binary, so the feedback travels in headers:
    ``X-Schedule-Version`` (vN) when a new version was saved, plus status and
    message whenever a snapshot was requested.
    """
    if version is None:
        return
    headers["X-Schedule-Version-Status"] = "saved" if version.saved else "skipped"
    headers["X-Schedule-Version-Message"] = version.message
    if version.saved:
        headers["X-Schedule-Version"] = f"v{version.version_number}"


class SeasonViewSet(viewsets.ModelViewSet):
    queryset = Season.objects.all()
    serializer_class = SeasonSerializer

    @action(detail=False, methods=["post"])
    def import_schedule(self, request):
        """Import a schedule CSV for this season.

        Accepts either a file upload ('file' field) or raw text ('csv_text' field).
        Optional: 'replace' (boolean, default False) — if True, deletes existing
        games before importing; if False, matches and updates existing games.
        """
        csv_file = request.FILES.get("file")
        csv_text = request.data.get("csv_text", "")
        season_name = request.data.get("season_name", "2025-2026")
        replace = request.data.get("replace", False)

        if csv_file:
            csv_text = csv_file.read().decode("utf-8-sig")

        if not csv_text:
            return Response(
                {
                    "detail": (
                        "Provide a 'file' field or 'csv_text' field with the CSV.",
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        result = import_schedule(csv_text, season_name, replace=bool(replace))
        return Response(result, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def stats(self, request, pk=None):
        """Get aggregate statistics for a season."""
        season = self.get_object()
        half = request.query_params.get("half")
        data = stats_logic.get_season_stats(season, half=half)
        return Response(data)

    @action(detail=True, methods=["get"])
    def leaderboard(self, request, pk=None):
        """Get leaderboard of players by effective task count."""
        season = self.get_object()
        top = int(request.query_params.get("top", 10))
        half = request.query_params.get("half")
        data = stats_logic.get_leaderboard(season, top=top, half=half)
        return Response(data)

    @action(detail=True, methods=["get"])
    def export_pdf(self, request, pk=None):
        """Export the task schedule as a PDF.

        Optional query params (issue #3):
        - ``save_version=1`` — also capture an immutable snapshot of the whole
          season (deduped against the latest version).
        - ``note`` — free-text note stored with the snapshot.
        When a snapshot is saved, the response filename gains a ``_vN`` suffix
        so the downloaded file matches the stored version.

        Optional query params (issue #9) — which games to render:
        - ``half=1|2`` — only that half of the season.
        - ``game_ids=3,7,12`` — an explicit selection (mutually exclusive
          with ``half``).
        - ``full_season_stats=1`` — compute the summary sections over the
          whole season even when the rendered games are scoped.
        The snapshot (when requested) always records the entire season,
        regardless of scope.
        """
        season = self.get_object()
        half, game_ids = _parse_export_scope(request)
        if game_ids:
            _validate_game_ids(season, game_ids)
        full_season_stats = bool(request.query_params.get("full_season_stats"))
        # Render first: the exact bytes are what get stored as the version's
        # artifact (issue #6), so download == what was distributed.
        pdf_bytes = export_schedule_pdf(
            season, half=half, game_ids=game_ids, full_season_stats=full_season_stats
        )
        version_result = _maybe_save_version(
            request, season, artifact=pdf_bytes, artifact_format="pdf"
        )
        filename = _export_filename(season.name, version_result, "pdf")
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        _add_version_headers(headers, version_result)
        return HttpResponse(pdf_bytes, content_type="application/pdf", headers=headers)

    @action(detail=True, methods=["get"])
    def export_ics(self, request, pk=None):
        """Export the task schedule as an .ics calendar file."""
        season = self.get_object()
        ics_bytes = export_schedule_ics(season)
        return HttpResponse(
            ics_bytes,
            content_type="text/calendar; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="schedule_{season.name}.ics"'
                ),
            },
        )

    @action(detail=True, methods=["get"])
    def export_csv(self, request, pk=None):
        """Export the task schedule (assignments) as a CSV.

        Accepts the same optional ``save_version``/``note`` params as
        ``export_pdf`` (see there), plus the same ``half``/``game_ids``
        scope params. ``full_season_stats`` does not apply: the CSV has no
        summary sections.
        """
        season = self.get_object()
        half, game_ids = _parse_export_scope(request)
        if game_ids:
            _validate_game_ids(season, game_ids)
        # Render first: store the exact bytes as the version's artifact so a
        # later download is byte-for-byte identical to this one (issue #6).
        csv_text = export_schedule_csv(season, half=half, game_ids=game_ids)
        csv_bytes = csv_text.encode("utf-8")
        version_result = _maybe_save_version(
            request, season, artifact=csv_bytes, artifact_format="csv"
        )
        filename = _export_filename(season.name, version_result, "csv")
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        _add_version_headers(headers, version_result)
        return HttpResponse(csv_bytes, content_type="text/csv", headers=headers)

    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        """List this season's saved schedule versions, newest first (issue #6).

        Each entry carries number, timestamp, note, format, and whether it has
        a downloadable artifact. The response also reports ``live_matches`` —
        whether the live schedule still matches the latest version (null when
        the season has no versions).
        """
        season = self.get_object()
        versions = season.versions.order_by("-number")
        # NOTE: the list key is "versions", NOT "results" — the frontend
        # request() helper treats any {results: [...]} body as a DRF paginated
        # page and would unwrap it, dropping "live_matches".
        return Response(
            {
                "live_matches": is_current(season),
                "versions": [
                    {
                        "number": v.number,
                        "created_at": v.created_at,
                        "note": v.note,
                        "artifact_format": v.artifact_format,
                        "has_artifact": bool(v.artifact),
                    }
                    for v in versions
                ],
            }
        )

    @action(detail=True, methods=["post"], url_path="versions/compare")
    def compare_versions(self, request, pk=None):
        """Compare two schedule states and return a per-member change list.

        Body: ``{"from": "v3" | "live", "to": "v4" | "live"}``. ``from`` is the
        baseline (older) state and ``to`` the target (newer) state; "added" is
        what appears in ``to`` but not ``from``, "removed" the reverse. Read-
        only — nothing is modified. See :mod:`core.schedule_diff` for the rules.
        """
        season = self.get_object()
        body = request.data or {}
        from_ref = body.get("from")
        to_ref = body.get("to")
        if from_ref is None or to_ref is None:
            return Response(
                {"detail": "Both 'from' and 'to' are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        old_payload = _resolve_version_payload(season, from_ref)
        new_payload = _resolve_version_payload(season, to_ref)
        return Response(diff_schedules(old_payload, new_payload))

    @action(
        detail=True,
        methods=["get"],
        url_path=r"versions/(?P<number>[0-9]+)/download",
    )
    def version_download(self, request, pk=None, number=None):
        """Download the exact stored artifact of a schedule version (issue #6).

        Returns the bytes captured at save time — never re-rendered — so the
        file is byte-for-byte identical to what was distributed. Versions
        predating artifact storage (or without one) get a 404 with a clear
        message.
        """
        season = self.get_object()
        try:
            version = season.versions.get(number=int(number))
        except ScheduleVersion.DoesNotExist:
            return Response(
                {"detail": f"Schedule version v{number} not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if not version.artifact:
            return Response(
                {"detail": "This version has no stored document to download."},
                status=status.HTTP_404_NOT_FOUND,
            )
        content_type = (
            "application/pdf"
            if version.artifact_format == "pdf"
            else "text/csv; charset=utf-8"
        )
        filename = f"schedule_{season.name}_v{version.number}.{version.artifact_format}"
        return HttpResponse(
            version.artifact,
            content_type=content_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @action(detail=True, methods=["get"])
    def conflicts(self, request, pk=None):
        """Find task assignments that are no longer valid.

        Returns a list of assignments where the player has become ineligible
        due to newly added games (e.g., away games on the same day).
        """
        season = self.get_object()
        conflicts = find_conflicting_assignments(season=season)
        return Response(
            [
                {
                    "assignment_id": c["assignment"].id,
                    "player_id": c["player"].id,
                    "player_name": c["player"].full_name,
                    "task_type": c["task"].get_task_type_display(),
                    "game_id": c["game"].id,
                    "game_date": c["game"].date.isoformat(),
                    "game": str(c["game"]),
                    "reason": c["reason"],
                }
                for c in conflicts
            ]
        )

    @action(detail=True, methods=["get"])
    def gym_coverage(self, request, pk=None):
        """Compute which home games are covered by gym reservations."""
        season = self.get_object()
        data = get_gym_coverage(season)
        return Response(data)


class TeamViewSet(viewsets.ModelViewSet):
    queryset = Team.objects.all()
    serializer_class = TeamSerializer


class PlayerViewSet(viewsets.ModelViewSet):
    queryset = Player.objects.all()
    serializer_class = PlayerSerializer

    @action(detail=False, methods=["post"])
    def import_members(self, request):
        """Import a members CSV (players and teams).

        Accepts either a file upload ('file' field) or raw text ('csv_text' field).
        """
        csv_file = request.FILES.get("file")
        csv_text = request.data.get("csv_text", "")
        upsert = request.data.get("upsert", True)

        if csv_file:
            csv_text = csv_file.read().decode("utf-8-sig")

        if not csv_text:
            return Response(
                {
                    "detail": (
                        "Provide a 'file' field or 'csv_text' field with the CSV.",
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        result = import_members(csv_text, upsert=upsert)
        return Response(result, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"])
    def export_members(self, request):
        """Export all team members as a CSV (same format as the members import)."""
        csv_text = export_members_csv()
        return HttpResponse(
            csv_text,
            content_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="members.csv"',
            },
        )

    @action(detail=False, methods=["get"])
    def eligible(self, request):
        """Get eligible players for a task, with eligibility indicator."""
        task_id = request.query_params.get("task")
        if task_id is None:
            return Response(
                {"detail": "Provide task query parameter."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            task = Task.objects.get(pk=task_id)
        except Task.DoesNotExist:
            return Response(
                {"detail": "Task not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        results = get_eligible_players_with_indicator(task)
        data = [
            {
                "id": player.id,
                "first_name": player.first_name,
                "last_name": player.last_name,
                "full_name": player.full_name,
                "is_coach": player.is_coach,
                "team": player.team.name,
                "eligible": eligible,
            }
            for player, eligible in results
        ]
        return Response(data)

    @action(detail=True, methods=["get"])
    def stats(self, request, pk=None):
        """Get statistics for a specific player."""
        player = self.get_object()
        season_name = request.query_params.get("season")
        half = request.query_params.get("half")
        season = None
        if season_name:
            try:
                season = Season.objects.get(name=season_name)
            except Season.DoesNotExist:
                return Response(
                    {"detail": "Season not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )
        data = stats_logic.get_player_stats(player, season, half)
        return Response(data)

    @action(detail=True, methods=["get"])
    def upcoming(self, request, pk=None):
        """Get upcoming assignments for a player."""
        player = self.get_object()
        limit = int(request.query_params.get("limit", 20))
        data = stats_logic.get_upcoming_assignments(player, limit=limit)
        return Response(data)


class GameViewSet(viewsets.ModelViewSet):
    serializer_class = GameSerializer

    def get_queryset(self):
        qs = Game.objects.all()
        season = self.request.query_params.get("season")
        if season:
            qs = qs.filter(season_id=season)
        return qs

    def perform_create(self, serializer):
        game = serializer.save()
        from hoops_planner.core.importers import _ensure_task_slots

        _ensure_task_slots(game)

    @action(detail=True, methods=["get"])
    def tasks_with_assignments(self, request, pk=None):
        """Get all tasks for this game with nested assignments."""
        game = self.get_object()
        tasks = (
            Task.objects.filter(game=game)
            .select_related("game")
            .prefetch_related(
                "assignments__player",
                "assignments__player__team",
                "assignments__player__coached_teams",
            )
            .order_by("task_type", "slot_number")
        )
        # Precompute each assigned player's effective multiplier in a couple of
        # queries so the serializer doesn't fire one per assignment.
        players = list({a.player for t in tasks for a in t.assignments.all()})
        multiplier_map = stats_logic.effective_multiplier_map(players, {game.date})
        # Players who already hold more than one task on this date (any game),
        # so the UI can flag double-duty. One query.
        same_day_multi = set(
            TaskAssignment.objects.filter(task__game__date=game.date)
            .values("player_id")
            .annotate(n=Count("id"))
            .filter(n__gte=2)
            .values_list("player_id", flat=True)
        )
        # Assignments that became invalid after roster/schedule changes, so
        # the UI can flag them. Batched in a few queries (see the helper).
        conflict_reason_map = find_conflicts_for_game(game)
        # Players whose own team plays on this date far enough from the task's
        # time to be a genuine second commitment (not just "already at the gym").
        two_game_players = stats_logic.non_adjacent_own_team_games(
            players, game, suggestion_logic.ADJACENT_TIME_WINDOW
        )
        serializer = TaskWithAssignmentsSerializer(
            tasks,
            many=True,
            context={
                "effective_multiplier_map": multiplier_map,
                "same_day_multi_players": same_day_multi,
                "conflict_reason_map": conflict_reason_map,
                "two_game_players": two_game_players,
            },
        )
        return Response(serializer.data)

    @action(detail=True, methods=["post"])
    def clear_assignments(self, request, pk=None):
        """Remove all task assignments for this game."""
        game = self.get_object()
        count, _ = TaskAssignment.objects.filter(task__game=game).delete()
        return Response({"cleared": count})


class TaskViewSet(viewsets.ModelViewSet):
    queryset = Task.objects.all()
    serializer_class = TaskSerializer

    def get_queryset(self):
        qs = Task.objects.all()
        game = self.request.query_params.get("game")
        if game:
            qs = qs.filter(game_id=game)
        season = self.request.query_params.get("season")
        if season:
            qs = qs.filter(game__season_id=season)
        needs_replacement = self.request.query_params.get("needs_replacement")
        if needs_replacement is not None:
            try:
                needs_replacement = serializers.BooleanField().to_internal_value(
                    needs_replacement
                )
            except serializers.ValidationError as exc:
                raise ValidationError(
                    {"needs_replacement": exc.detail}
                ) from exc
            qs = qs.filter(needs_replacement=needs_replacement)
        return qs

    @action(detail=True, methods=["post"])
    def mark_needs_replacement(self, request, pk=None):
        """Flag a task for replacement and remove its current assignment."""
        task = self.get_object()
        with transaction.atomic():
            task.needs_replacement = True
            task.save(update_fields=["needs_replacement"])
            TaskAssignment.objects.filter(task=task).delete()
        return Response(TaskSerializer(task).data)

    @action(detail=True, methods=["post"])
    def clear_needs_replacement(self, request, pk=None):
        """Clear a replacement flag, for example when it was set by mistake."""
        task = self.get_object()
        task.needs_replacement = False
        task.save(update_fields=["needs_replacement"])
        return Response(TaskSerializer(task).data)

    @action(detail=True, methods=["get"])
    def suggestions(self, request, pk=None):
        """Get candidate suggestions for a task slot."""
        task = self.get_object()
        limit = int(request.query_params.get("limit", 5))
        candidates = suggestion_logic.suggest_candidates(task, limit=limit)
        serializer = PlayerSerializer(candidates, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def candidate_details(self, request, pk=None):
        """Get detailed candidate info with task count and at_gym flag."""
        task = self.get_object()
        limit = int(request.query_params.get("limit", 5))
        details = suggestion_logic.get_candidate_details(task, limit=limit)
        data = [
            {
                "player": PlayerSerializer(player).data,
                "task_count": player.assignments.count(),
                "at_gym": position,
                "suggestion_reason": reason,
                "has_other_task_same_day": has_same_day,
            }
            for player, task_count, position, reason, has_same_day in details
        ]
        return Response(data)

    @action(detail=True, methods=["get"])
    def team_eligibility(self, request, pk=None):
        """Get all teams with their members, eligibility, and task counts."""
        task = self.get_object()
        results = suggestion_logic.get_team_eligibility(task)
        data = []
        for team_result in results:
            data.append(
                {
                    "team": TeamSerializer(team_result["team"]).data,
                    "players": [
                        {
                            "player": PlayerSerializer(p["player"]).data,
                            "eligible": p["eligible"],
                            "ineligible_reason": p.get("ineligible_reason"),
                            "task_count": p["task_count"],
                            "at_gym": p["at_gym"],
                            "has_other_task_same_day": p["has_same_day_task"],
                        }
                        for p in team_result["players"]
                    ],
                    "eligible_count": team_result["eligible_count"],
                    "at_gym_day": team_result["at_gym_day"],
                    "total_tasks": team_result["total_tasks"],
                }
            )
        return Response(data)


class TaskAssignmentViewSet(viewsets.ModelViewSet):
    queryset = TaskAssignment.objects.all()
    serializer_class = TaskAssignmentSerializer


@api_view(["GET", "PUT"])
@permission_classes([AllowAny])
def site_config(request):
    """Get or update site-wide configuration.

    GET is public so the login screen can show the club name before auth;
    PUT requires an authenticated user (checked explicitly).
    """
    config = SiteConfig.load()
    if request.method == "GET":
        return Response(
            {
                "club_name": config.club_name,
                "gym_game_duration_minutes": config.gym_game_duration_minutes,
                "gym_margin_before_minutes": config.gym_margin_before_minutes,
                "gym_margin_after_minutes": config.gym_margin_after_minutes,
            }
        )
    if not request.user.is_authenticated:
        return Response(
            {"detail": "Authentication required."},
            status=status.HTTP_403_FORBIDDEN,
        )
    update_fields = []
    if "club_name" in request.data:
        config.club_name = request.data["club_name"].strip()[:100]
        update_fields.append("club_name")
    if "gym_game_duration_minutes" in request.data:
        val = int(request.data["gym_game_duration_minutes"])
        config.gym_game_duration_minutes = val  # ty: ignore[invalid-assignment]
        update_fields.append("gym_game_duration_minutes")
    if "gym_margin_before_minutes" in request.data:
        val = int(request.data["gym_margin_before_minutes"])
        config.gym_margin_before_minutes = val  # ty: ignore[invalid-assignment]
        update_fields.append("gym_margin_before_minutes")
    if "gym_margin_after_minutes" in request.data:
        config.gym_margin_after_minutes = int(request.data["gym_margin_after_minutes"])  # ty: ignore[invalid-assignment]
        update_fields.append("gym_margin_after_minutes")
    config.save(update_fields=update_fields)
    return Response(
        {
            "club_name": config.club_name,
            "gym_game_duration_minutes": config.gym_game_duration_minutes,
            "gym_margin_before_minutes": config.gym_margin_before_minutes,
            "gym_margin_after_minutes": config.gym_margin_after_minutes,
        }
    )


class SettingsViewSet(viewsets.ViewSet):
    """Read/update per-team staffing settings."""

    def list(self, request):
        """Return settings for every team."""
        teams = Team.objects.all()
        serializer = TeamSerializer(teams, many=True)
        return Response(serializer.data)

    def update(self, request, pk=None):
        """Update the settings for a single team (pk is the team id)."""
        try:
            team = Team.objects.get(pk=pk)
        except Team.DoesNotExist:
            return Response(
                {"detail": "Unknown team."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = TeamSerializer(team, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class GymReservationViewSet(viewsets.ModelViewSet):
    queryset = GymReservation.objects.all()
    serializer_class = GymReservationSerializer

    def get_queryset(self):
        qs = GymReservation.objects.all()
        season = self.request.query_params.get("season")
        if season:
            qs = qs.filter(season_id=season)
        return qs


class AvailabilityViewSet(viewsets.ViewSet):
    """Show, per day, which members are unavailable due to away games.

    An away game for a team makes every member of that team (players and
    coaches) and anyone who coaches that team unavailable for tasks that day.
    This view surfaces that information so planners can see *why* a member
    cannot be assigned.
    """

    def list(self, request):
        season_id = request.query_params.get("season")
        if not season_id:
            return Response(
                {"detail": "Provide a 'season' query parameter."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        away_games = (
            Game.objects.filter(season_id=season_id, game_type=Game.GameType.AWAY)
            .select_related("own_team")
            .order_by("date", "time")
        )

        by_date: dict[str, list[dict[str, object]]] = {}
        for game in away_games:
            team = game.own_team
            players = list(
                Player.objects.filter(team=team).values(
                    "id", "first_name", "last_name", "is_coach"
                )
            )
            coaches_of_team = list(
                Player.objects.filter(coached_teams=team).values(
                    "id", "first_name", "last_name", "is_coach"
                )
            )
            seen = set()
            members = []
            for p in players + coaches_of_team:
                if p["id"] in seen:
                    continue
                seen.add(p["id"])
                members.append(
                    {
                        "id": p["id"],
                        "name": f"{p['first_name']} {p['last_name']}",
                        "is_coach": p["is_coach"],
                    }
                )

            entry = {
                "game_id": game.id,
                "team": TeamSerializer(team).data,
                "opponent": game.opponent,
                "time": game.time.strftime("%H:%M") if game.time else "",
                "member_count": len(members),
                "members": members,
            }
            by_date.setdefault(str(game.date), []).append(entry)

        data = [
            {"date": date, "away_games": games}
            for date, games in sorted(by_date.items())
        ]
        return Response(data)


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
        from hoops_planner.core.models import Task

        task = Task.objects.filter(id=task_id, game=game).first()

    ics_bytes = _generate_single_game_ics(game, task)
    label = ""
    if task:
        from hoops_planner.core.calendar_export import TASK_LABELS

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
    from datetime import datetime

    from hoops_planner.core.calendar_export import (
        DEFAULT_GAME_DURATION,
        TASK_LABELS,
    )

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


@api_view(["POST"])
@permission_classes([IsAdminUser])
def seed(request):
    """Seed demo data (admin only, and only when DEBUG is enabled).

    A development convenience so the Playwright e2e fixture — or a human — can
    populate the database over HTTP without needing shell access to the
    backend container. It is disabled entirely outside DEBUG.
    """
    if not settings.DEBUG:
        return Response(
            {"detail": "Seeding is only available in DEBUG mode."},
            status=status.HTTP_403_FORBIDDEN,
        )
    summary = seed_demo_data()
    return Response(summary, status=status.HTTP_201_CREATED)
