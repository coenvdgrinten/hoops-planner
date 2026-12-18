"""Player model."""

from django.db import models
from django.db.models import QuerySet

from hoops_planner.core.models.team import Team


class Player(models.Model):
    """A club member who can be assigned tasks."""

    class RefereeCertification(models.TextChoices):
        NONE = "NONE", "None"
        T1 = "T1", "T1"
        T2 = "T2", "T2"
        T3 = "T3", "T3"
        T4 = "T4", "T4"
        T5 = "T5", "T5"
        T6 = "T6", "T6"
        F = "F", "F-diploma"
        SENIOR = "SENIOR", "Senior"

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    team = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name="players",
    )
    is_coach = models.BooleanField(default=False)
    coached_teams = models.ManyToManyField(
        Team,
        related_name="coaches",
        blank=True,
        help_text="Teams this player coaches (in addition to their own team).",
    )
    referee_certification = models.CharField(
        max_length=10,
        choices=RefereeCertification.choices,
        default=RefereeCertification.NONE,
    )
    is_exempt = models.BooleanField(
        default=False,
        help_text=(
            "Whether this player is exempt from task assignments (e.g., board members)."
        ),
    )

    class Meta:
        ordering = ["last_name", "first_name"]

    def __str__(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def all_teams(self) -> QuerySet[Team]:
        """Return all teams this player is responsible for (own + coached)."""
        return Team.objects.filter(
            models.Q(pk=self.team.pk) | models.Q(pk__in=self.coached_teams.all())
        ).distinct()
