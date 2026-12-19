"""Task assignment model."""

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import QuerySet

from hoops_planner.core.models.player import Player
from hoops_planner.core.models.task import Task, TaskType


class TaskAssignment(models.Model):
    """An assignment of a player to a task."""

    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name="assignments",
    )
    player = models.ForeignKey(
        Player,
        on_delete=models.CASCADE,
        related_name="assignments",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ["task", "player"]

    def clean(self) -> None:
        """Enforce the no-double-booking rules at the model level.

        These mirror the checks in ``TaskAssignmentSerializer.create`` so the
        rules hold for any write path (not only the serializer). Direct DB
        writes (e.g. fixtures, management commands) bypass this by calling
        ``save()`` without ``full_clean()``; the API always validates.
        """
        super().clean()
        if self.task_id is None or self.player_id is None:
            return
        self._check_one_assignment_per_task()
        self._check_not_double_booked_in_game()
        self._check_not_double_booked_at_same_time()
        self._check_not_own_team_game()

    def _excluding_self(
        self, assignees: QuerySet["TaskAssignment"]
    ) -> QuerySet["TaskAssignment"]:
        """The assignees query with this assignment excluded, when updating.

        On create ``pk`` is None, so every rule checks all existing rows;
        on update a row must not conflict with itself.
        """
        if self.pk is not None:
            return assignees.exclude(pk=self.pk)
        return assignees

    def _check_one_assignment_per_task(self) -> None:
        """A task slot holds at most one assignment.

        ``unique_together`` also guards this at the database level; this
        check surfaces a clear message instead of a constraint error.
        """
        assignees = self._excluding_self(TaskAssignment.objects.filter(task=self.task))
        if assignees.exists():
            raise ValidationError(
                "This task already has an assignment. Remove it first."
            )

    def _check_not_double_booked_in_game(self) -> None:
        """The player must not hold another task in the same game."""
        assignees = self._excluding_self(
            TaskAssignment.objects.filter(
                player=self.player,
                task__game=self.task.game,
            )
        )
        if assignees.exists():
            raise ValidationError(
                "This player is already assigned to another task in this game."
            )

    def _check_not_double_booked_at_same_time(self) -> None:
        """The player must not hold another task at the same date/time.

        Games on different courts share a time slot exactly, so this catches
        a player booked onto two simultaneous games.
        """
        assignees = self._excluding_self(
            TaskAssignment.objects.filter(
                player=self.player,
                task__game__date=self.task.game.date,
                task__game__time=self.task.game.time,
            ).exclude(task__game=self.task.game)
        )
        if assignees.exists():
            raise ValidationError(
                "This player is already assigned to another task at this time."
            )

    def _check_not_own_team_game(self) -> None:
        """The player must not be assigned to their own team's game.

        Exception: SCORER/TIMER tasks on a ``parent_responsible`` team, where
        parents are expected to fill those slots for their kid's team.
        ``own_team`` is always the club team the game is for, so the player's
        team is involved only when it is the own_team.
        """
        game = self.task.game
        if game.own_team_id != self.player.team_id:
            return
        is_parent_slot = (
            self.task.task_type in (TaskType.SCORER, TaskType.TIMER)
            and game.own_team.parent_responsible
        )
        if is_parent_slot:
            return
        raise ValidationError("A player cannot be assigned to their own team's game.")

    def __str__(self) -> str:
        return f"{self.player} -> {self.task}"
