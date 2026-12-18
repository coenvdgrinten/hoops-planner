"""Site configuration model."""

from django.db import models


class SiteConfig(models.Model):
    """Singleton for site-wide configuration (club name, gym settings, etc.)."""

    club_name = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Club or organization name shown in the header and PDF.",
    )
    gym_game_duration_minutes = models.PositiveIntegerField(
        default=90,
        help_text="Duration of a single game in minutes (used for coverage checks).",
    )
    gym_margin_before_minutes = models.PositiveIntegerField(
        default=30,
        help_text="Setup/warm-up margin before the first game in a reservation block.",
    )
    gym_margin_after_minutes = models.PositiveIntegerField(
        default=15,
        help_text="Cleanup margin after the last game in a reservation block.",
    )

    class Meta:
        verbose_name = "Site Configuration"
        verbose_name_plural = "Site Configuration"

    def __str__(self) -> str:
        return self.club_name or "(not set)"

    @classmethod
    def load(cls) -> "SiteConfig":
        """Return the singleton config row, creating it on first use."""
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
