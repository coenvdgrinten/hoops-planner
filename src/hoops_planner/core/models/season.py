"""Season model."""

from django.db import models


class Season(models.Model):
    """A basketball season."""

    name = models.CharField(max_length=50, unique=True)  # e.g. "2025-2026"

    class Meta:
        ordering = ["-name"]

    def __str__(self) -> str:
        return self.name
