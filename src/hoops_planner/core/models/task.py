"""Task model and task type choices."""

from django.db import models

from hoops_planner.core.models.game import Game


class TaskType(models.TextChoices):
    REFEREE = "REFEREE", "Referee"
    SCORER = "SCORER", "Scorer"
    TIMER = "TIMER", "Timer"
    SECOND_24_OPERATOR = "24_SECOND_OPERATOR", "24 Second Operator"


class Task(models.Model):
    """A task slot that needs to be filled for a game."""

    game = models.ForeignKey(
        Game,
        on_delete=models.CASCADE,
        related_name="tasks",
    )
    task_type = models.CharField(
        max_length=20,
        choices=TaskType.choices,
    )
    slot_number = models.PositiveIntegerField(
        default=1,
        help_text=(
            "Slot number for tasks that need multiple people "
            "(e.g., Referee 1, Referee 2)."
        ),
    )
    optional = models.BooleanField(
        default=False,
        help_text=(
            "Whether this slot is optional (e.g. a 2nd referee that is not "
            "required to be filled)."
        ),
    )
    needs_replacement = models.BooleanField(
        default=False,
        help_text="Whether this task needs a replacement assignment.",
    )
    multiplier = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=1.0,
        help_text=(
            "Custom multiplier for how much this task counts toward a member's "
            "effective task total (e.g. 2 for a task that counts double). "
            "Combined with the away-day multiplier."
        ),
    )

    class Meta:
        ordering = ["task_type", "slot_number", "game"]
        unique_together = ["game", "task_type", "slot_number"]

    def __str__(self) -> str:
        return f"{self.get_task_type_display()} {self.slot_number} - {self.game}"
