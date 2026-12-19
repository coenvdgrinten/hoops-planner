"""Team model."""

from django.db import models


class Team(models.Model):
    """A basketball team within the club."""

    class AgeCategory(models.TextChoices):
        X10 = "X10", "X10"
        X12 = "X12", "X12"
        X14 = "X14", "X14"
        X16 = "X16", "X16"
        VSE = "VSE", "VSE"
        M16 = "M16", "M16"
        M18 = "M18", "M18"
        M22 = "M22", "M22"
        MSE = "MSE", "MSE"

    name = models.CharField(max_length=100, unique=True)  # e.g. "Demo X10-1"
    age_category = models.CharField(
        max_length=10,
        choices=AgeCategory.choices,
    )
    # Task slot configuration — varies by team level within an age category
    required_referees = models.PositiveIntegerField(
        default=2,
        help_text="Number of referee slots that must be filled.",
    )
    optional_referees = models.PositiveIntegerField(
        default=0,
        help_text="Additional referee slots that are optional.",
    )
    require_scorer = models.BooleanField(
        default=True,
        help_text="Whether a scorer slot is required.",
    )
    require_timer = models.BooleanField(
        default=True,
        help_text="Whether a timer slot is required.",
    )
    requires_24_second_operator = models.BooleanField(
        default=False,
        help_text="Whether a 24-second operator slot is required.",
    )
    parent_responsible = models.BooleanField(
        default=False,
        help_text=(
            "Whether parents (not players) are responsible for "
            "scorer and timer tasks on this team."
        ),
    )

    class Meta:
        ordering = ["age_category", "name"]

    def __str__(self) -> str:
        return self.name
