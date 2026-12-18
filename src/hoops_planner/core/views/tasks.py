"""Views for tasks: replacement marking and candidate suggestions."""

from django.db import transaction
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from hoops_planner.core.models import Task, TaskAssignment
from hoops_planner.core.serializers import (
    PlayerSerializer,
    TaskSerializer,
    TeamSerializer,
)
from hoops_planner.core.services import suggestions as suggestion_logic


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
                raise ValidationError({"needs_replacement": exc.detail}) from exc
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
