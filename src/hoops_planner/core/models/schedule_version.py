"""Schedule version model."""

from django.db import models

from hoops_planner.core.models.season import Season


class ScheduleVersion(models.Model):
    """An immutable snapshot of a season's task schedule.

    Captured when the planner distributes a schedule (PDF/CSV export) so later
    exports can be compared against it. See ``CONTEXT.md`` ("Schedule Version")
    and ``core/services/schedule_versions.py`` for the payload shape and capture
    rules (per-season vN numbering, content-hash dedupe against the latest
    version, keep-all retention).
    """

    season = models.ForeignKey(
        Season,
        on_delete=models.CASCADE,
        related_name="versions",
    )
    number = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    note = models.CharField(
        max_length=500,
        blank=True,
        default="",
        help_text="Optional free-text note recording why this version was sent.",
    )
    content_hash = models.CharField(
        max_length=64,
        help_text="SHA-256 over the normalized payload, used for dedupe.",
    )
    payload = models.JSONField(
        help_text="Canonical games/tasks/assignments for the whole season.",
    )
    # The exact document that was generated when the version was captured, so
    # a download is byte-for-byte identical to what was distributed (issue #6).
    # Never re-rendered from the payload with current layout code.
    artifact = models.BinaryField(
        null=True,
        blank=True,
        help_text="Exact PDF/CSV bytes generated at capture time.",
    )
    artifact_format = models.CharField(
        max_length=8,
        blank=True,
        default="",
        choices=[("pdf", "PDF"), ("csv", "CSV")],
        help_text="Format of the stored artifact.",
    )

    class Meta:
        ordering = ["season", "number"]
        unique_together = ["season", "number"]

    def __str__(self) -> str:
        return f"{self.season} v{self.number}"
