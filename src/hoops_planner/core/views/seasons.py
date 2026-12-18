"""Views for seasons: schedule import, stats, exports, versions, conflicts."""

from typing import Literal

from django.http import HttpResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from hoops_planner.core.exports.calendar_export import export_schedule_ics
from hoops_planner.core.exports.csv_export import export_schedule_csv
from hoops_planner.core.exports.pdf_export import export_schedule_pdf
from hoops_planner.core.models import ScheduleVersion, Season
from hoops_planner.core.serializers import SeasonSerializer
from hoops_planner.core.services import statistics as stats_logic
from hoops_planner.core.services.eligibility import find_conflicting_assignments
from hoops_planner.core.services.gym_coverage import get_gym_coverage
from hoops_planner.core.services.importers import import_schedule
from hoops_planner.core.services.schedule_versions import (
    SaveVersionResult,
    is_current,
    save_version,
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
        raise ValidationError({"game_ids": "All game ids must belong to this season."})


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
