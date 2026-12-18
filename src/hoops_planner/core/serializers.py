"""Serializers for the Hoops Planner API."""

from django.core.exceptions import ValidationError
from django.db import transaction
from rest_framework import serializers

from hoops_planner.core.models import (
    Game,
    GymReservation,
    Player,
    Season,
    Task,
    TaskAssignment,
    Team,
)
from hoops_planner.core.services.eligibility import get_ineligibility_reason


class TeamSerializer(serializers.ModelSerializer):
    total_tasks = serializers.SerializerMethodField()

    class Meta:
        model = Team
        fields = [
            "id",
            "name",
            "age_category",
            "required_referees",
            "optional_referees",
            "require_scorer",
            "require_timer",
            "requires_24_second_operator",
            "parent_responsible",
            "total_tasks",
        ]

    def get_total_tasks(self, obj) -> int:
        """Season-wide count of tasks assigned to this team's members."""
        return TaskAssignment.objects.filter(player__team=obj).count()


class PlayerSerializer(serializers.ModelSerializer):
    team = TeamSerializer(read_only=True)
    team_id = serializers.PrimaryKeyRelatedField(
        queryset=Team.objects.all(),
        source="team",
        write_only=True,
    )
    coached_teams = serializers.PrimaryKeyRelatedField(
        queryset=Team.objects.all(),
        many=True,
        required=False,
    )

    class Meta:
        model = Player
        fields = [
            "id",
            "first_name",
            "last_name",
            "full_name",
            "team",
            "team_id",
            "is_coach",
            "coached_teams",
            "referee_certification",
            "is_exempt",
        ]
        read_only_fields = ["full_name"]


class SeasonSerializer(serializers.ModelSerializer):
    class Meta:
        model = Season
        fields = ["id", "name"]


class GameSerializer(serializers.ModelSerializer):
    own_team = TeamSerializer(read_only=True)
    own_team_id = serializers.PrimaryKeyRelatedField(
        queryset=Team.objects.all(),
        source="own_team",
        write_only=True,
    )

    class Meta:
        model = Game
        fields = [
            "id",
            "season",
            "own_team",
            "own_team_id",
            "opponent",
            "game_type",
            "date",
            "time",
            "court",
            "location",
            "half",
        ]


class TaskSerializer(serializers.ModelSerializer):
    game = GameSerializer(read_only=True)
    game_id = serializers.PrimaryKeyRelatedField(
        queryset=Game.objects.all(),
        source="game",
        write_only=True,
    )
    # Bounded to the range the UI offers so the API cannot store values
    # the app cannot display.
    multiplier = serializers.FloatField(min_value=1, max_value=3)

    class Meta:
        model = Task
        fields = [
            "id",
            "game",
            "game_id",
            "task_type",
            "slot_number",
            "optional",
            "needs_replacement",
            "multiplier",
        ]
        read_only_fields = ["needs_replacement"]


class TaskAssignmentSerializer(serializers.ModelSerializer):
    task = TaskSerializer(read_only=True)
    task_id = serializers.PrimaryKeyRelatedField(
        queryset=Task.objects.all(),
        source="task",
        write_only=True,
    )
    player = PlayerSerializer(read_only=True)
    player_id = serializers.PrimaryKeyRelatedField(
        queryset=Player.objects.all(),
        source="player",
        write_only=True,
    )
    is_parent = serializers.SerializerMethodField()
    effective_value = serializers.SerializerMethodField()
    has_other_task_same_day = serializers.SerializerMethodField()
    conflict_reason = serializers.SerializerMethodField()
    own_team_game_same_day = serializers.SerializerMethodField()

    class Meta:
        model = TaskAssignment
        fields = [
            "id",
            "task",
            "task_id",
            "player",
            "player_id",
            "assigned_at",
            "is_parent",
            "effective_value",
            "has_other_task_same_day",
            "conflict_reason",
            "own_team_game_same_day",
        ]

    def get_is_parent(self, obj: TaskAssignment) -> bool:
        """True when the player is acting as a parent for this task.

        Only applies when the *task's own team* is a ``parent_responsible``
        team and the player is a member or coach of that specific team. A
        player who merely coaches some other parent-responsible team (e.g. a
        VSE member coaching X12) must NOT be labelled a parent for an unrelated
        team's scorer/timer slot. Mirrors ``suggestions._is_parent_for_task``.
        """
        if obj.task.task_type not in ("SCORER", "TIMER"):
            return False
        own_team = obj.task.game.own_team
        if not own_team.parent_responsible:
            return False
        # Member or coach of the task's own team (uses prefetched data).
        if own_team.id == obj.player.team_id:
            return True
        return any(t.id == own_team.id for t in obj.player.coached_teams.all())

    def get_effective_value(self, obj: TaskAssignment) -> float:
        """How much this assignment counts toward the player's effective total.

        The day-based factor (2 when none of the player's teams has a game on
        the task's date, 1 otherwise — same rule as the season statistics)
        multiplied by the task's custom ``multiplier``.

        When the caller precomputes ``effective_multiplier_map`` and passes it
        via context (the bulk endpoints do), that value is used to avoid a
        per-assignment query. Otherwise fall back to the single-player helper.
        """
        multiplier_map = self.context.get("effective_multiplier_map")
        if multiplier_map is not None:
            base = multiplier_map[obj.player_id][obj.task.game.date]
        else:
            from hoops_planner.core.services.statistics import (
                effective_multiplier_for,
            )

            base = effective_multiplier_for(obj.player, obj.task.game.date)
        return float(base * obj.task.multiplier)

    def get_has_other_task_same_day(self, obj: TaskAssignment) -> bool:
        """True when the player holds another task on the game's date."""
        multi = self.context.get("same_day_multi_players")
        if multi is None:
            return (
                TaskAssignment.objects.filter(
                    player=obj.player,
                    task__game__date=obj.task.game.date,
                )
                .exclude(task=obj.task)
                .exists()
            )
        return obj.player_id in multi

    def get_conflict_reason(self, obj: TaskAssignment) -> str | None:
        """Why this assignment is no longer valid, or None when valid.

        The bulk endpoints precompute ``conflict_reason_map`` (assignment id
        → reason, via ``find_conflicts_for_game``) and pass it through
        context; without it the field is simply absent from the map lookup.
        """
        conflict_map = self.context.get("conflict_reason_map")
        if conflict_map is None:
            return None
        return conflict_map.get(obj.id)

    def get_own_team_game_same_day(self, obj: TaskAssignment) -> bool:
        """True when one of the player's teams plays on the task's date far
        enough from the task's time to be a genuine second commitment.

        A player whose team plays right before/after the task (within the
        adjacent window) is "already at the gym" and is not flagged; only a
        same-day own-team game outside that window is — e.g. their team VSE-2
        plays at 11:15 and they referee another game at 17:15. Uses the
        precomputed set from the view when available, else falls back to a
        per-player check.
        """
        two_game_players = self.context.get("two_game_players")
        if two_game_players is not None:
            return obj.player_id in two_game_players
        from hoops_planner.core.services import statistics as stats_logic
        from hoops_planner.core.services.suggestions import ADJACENT_TIME_WINDOW

        return obj.player_id in stats_logic.non_adjacent_own_team_games(
            [obj.player], obj.task.game, ADJACENT_TIME_WINDOW
        )

    def create(self, validated_data):
        task = validated_data["task"]
        player = validated_data["player"]

        reason = get_ineligibility_reason(player, task)
        if reason:
            raise serializers.ValidationError(reason)

        assignment = TaskAssignment(task=task, player=player)
        try:
            assignment.full_clean(exclude=["assigned_at"])
        except ValidationError as exc:
            raise serializers.ValidationError(exc.messages[0]) from exc

        with transaction.atomic():
            assignment = super().create(validated_data)
            if task.needs_replacement:
                task.needs_replacement = False
                task.save(update_fields=["needs_replacement"])
        return assignment


class GymReservationSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymReservation
        fields = [
            "id",
            "season",
            "date",
            "start_time",
            "end_time",
            "court",
            "note",
        ]

    def validate(self, attrs):
        start = attrs.get("start_time")
        end = attrs.get("end_time")
        if start is None and self.instance:
            start = self.instance.start_time
        if end is None and self.instance:
            end = self.instance.end_time
        if start and end and end <= start:
            raise serializers.ValidationError(
                {"end_time": "End time must be after start time."}
            )
        return attrs


class TaskWithAssignmentsSerializer(serializers.ModelSerializer):
    """Task serializer with nested assignments for bulk endpoints."""

    assignments = TaskAssignmentSerializer(
        many=True,
        read_only=True,
    )
    multiplier = serializers.FloatField(min_value=1, max_value=3)

    class Meta:
        model = Task
        fields = [
            "id",
            "game",
            "task_type",
            "slot_number",
            "optional",
            "needs_replacement",
            "multiplier",
            "assignments",
        ]
        read_only_fields = ["assigned_at"]
