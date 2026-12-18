"""Game model."""

from django.db import models

from hoops_planner.core.models.season import Season
from hoops_planner.core.models.team import Team


class Game(models.Model):
    """A scheduled game."""

    class GameType(models.TextChoices):
        HOME = "HOME", "Home"
        AWAY = "AWAY", "Away"

    class Court(models.TextChoices):
        COURT_1 = "1", "Court 1"
        COURT_2 = "2", "Court 2"

    class Half(models.TextChoices):
        FIRST = "1", "First Half"
        SECOND = "2", "Second Half"

    season = models.ForeignKey(
        Season,
        on_delete=models.CASCADE,
        related_name="games",
    )
    own_team = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name="own_games",
    )
    opponent = models.CharField(max_length=100)  # e.g. "Achilles '71"
    game_type = models.CharField(
        max_length=10,
        choices=GameType.choices,
        default=GameType.HOME,
    )
    date = models.DateField()
    time = models.TimeField()
    court = models.CharField(
        max_length=1,
        choices=Court.choices,
    )
    location = models.CharField(
        max_length=100,
        default="Den Ekkerman",
        help_text="Venue where the game is played.",
    )
    half = models.CharField(
        max_length=1,
        choices=Half.choices,
        default=Half.FIRST,
        help_text="Which half of the season this game belongs to.",
    )

    class Meta:
        ordering = ["half", "date", "time", "court"]
        # Prevent games on the same court at the same time within a season
        unique_together = ["season", "date", "time", "court"]

    def __str__(self) -> str:
        return f"{self.own_team} vs {self.opponent} ({self.date})"

    @property
    def time_slot_key(self) -> str:
        return f"{self.date}T{self.time}"
