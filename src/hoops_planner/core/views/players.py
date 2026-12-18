"""Views for players: import, export, eligibility lookup, stats."""

from django.http import HttpResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from hoops_planner.core.exports.csv_export import export_members_csv
from hoops_planner.core.models import Player, Season, Task
from hoops_planner.core.serializers import PlayerSerializer
from hoops_planner.core.services import statistics as stats_logic
from hoops_planner.core.services.eligibility import (
    get_eligible_players_with_indicator,
)
from hoops_planner.core.services.importers import import_members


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
