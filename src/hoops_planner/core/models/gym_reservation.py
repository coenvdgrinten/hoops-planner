"""Gym reservation model."""

from django.core.exceptions import ValidationError
from django.db import models

from hoops_planner.core.models.season import Season


class GymReservation(models.Model):
    """A reserved time block at the gym for a season.

    ``court`` scopes the booking to a single court, or is left blank to reserve
    the whole gym (every court). This lets clubs book just half the facility to
    save costs; the coverage engine checks each home game against the specific
    court it is scheduled on.
    """

    class CourtScope(models.TextChoices):
        WHOLE = "", "Whole gym"
        COURT_1 = "1", "Court 1"
        COURT_2 = "2", "Court 2"

    season = models.ForeignKey(
        Season,
        on_delete=models.CASCADE,
        related_name="gym_reservations",
    )
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    court = models.CharField(
        max_length=1,
        choices=CourtScope.choices,
        blank=True,
        default="",
        help_text="Which part of the gym is reserved. Blank = whole gym (all courts).",
    )
    note = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="Optional note (e.g. 'shared with volleyball club').",
    )

    class Meta:
        ordering = ["season", "date", "start_time"]

    def clean(self):
        """Ensure end_time is after start_time."""
        super().clean()
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError({"end_time": "End time must be after start time."})

    def __str__(self) -> str:
        return f"{self.date} {self.start_time:%H:%M}\u2013{self.end_time:%H:%M}"

    @property
    def duration_minutes(self) -> int:
        """Total duration of this reservation block in minutes."""
        from datetime import timedelta

        delta = timedelta(
            hours=self.end_time.hour, minutes=self.end_time.minute
        ) - timedelta(hours=self.start_time.hour, minutes=self.start_time.minute)
        return int(delta.total_seconds() // 60)
