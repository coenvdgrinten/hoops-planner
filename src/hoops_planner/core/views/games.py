"""Views for games: listing/filtering and task-with-assignments detail."""

from django.db.models import Count
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from hoops_planner.core.models import Game, Task, TaskAssignment
from hoops_planner.core.serializers import GameSerializer, TaskWithAssignmentsSerializer
from hoops_planner.core.services import statistics as stats_logic
from hoops_planner.core.services import suggestions as suggestion_logic
from hoops_planner.core.services.eligibility import find_conflicts_for_game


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
        from hoops_planner.core.services.importers import _ensure_task_slots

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
