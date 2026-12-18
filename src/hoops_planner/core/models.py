"""Core models for Hoops Planner."""

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import QuerySet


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

    name = models.CharField(max_length=100, unique=True)  # e.g. "Vido X10-1"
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


class Season(models.Model):
    """A basketball season."""

    name = models.CharField(max_length=50, unique=True)  # e.g. "2025-2026"

    class Meta:
        ordering = ["-name"]

    def __str__(self) -> str:
        return self.name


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

    def clean(self):
        """Enforce the no-double-booking rules at the model level.

        These mirror the checks in ``TaskAssignmentSerializer.create`` so the
        rules hold for any write path (not only the serializer). Direct DB
        writes (e.g. fixtures, management commands) bypass this by calling
        ``save()`` without ``full_clean()``; the API always validates.
        """
        super().clean()
        if self.task_id is None or self.player_id is None:
            return

        # A task slot holds at most one assignment (unique_together also guards
        # this, but surface a clear message here too).
        existing = TaskAssignment.objects.filter(task=self.task)
        if self.pk is not None:
            existing = existing.exclude(pk=self.pk)
        if existing.exists():
            raise ValidationError(
                "This task already has an assignment. Remove it first."
            )

        # Player must not already be assigned to another task in the same game.
        same_game = TaskAssignment.objects.filter(
            player=self.player,
            task__game=self.task.game,
        )
        if self.pk is not None:
            same_game = same_game.exclude(pk=self.pk)
        if same_game.exists():
            raise ValidationError(
                "This player is already assigned to another task in this game."
            )

        # Player must not be assigned to another task at the same date/time.
        same_time = TaskAssignment.objects.filter(
            player=self.player,
            task__game__date=self.task.game.date,
            task__game__time=self.task.game.time,
        ).exclude(task__game=self.task.game)
        if self.pk is not None:
            same_time = same_time.exclude(pk=self.pk)
        if same_time.exists():
            raise ValidationError(
                "This player is already assigned to another task at this time."
            )

        # Players must not be assigned to their own team's games.
        # Exception: SCORER/TIMER when parent_responsible=True.
        # ``own_team`` is always the club team the game is for, so the player's
        # team is involved only when it is the own_team.
        game = self.task.game
        if game.own_team_id == self.player.team_id:
            if self.task.task_type in (TaskType.SCORER, TaskType.TIMER):
                if not game.own_team.parent_responsible:
                    raise ValidationError(
                        "A player cannot be assigned to their own team's game."
                    )
            else:
                raise ValidationError(
                    "A player cannot be assigned to their own team's game."
                )

    def __str__(self) -> str:
        return f"{self.player} -> {self.task}"


class ScheduleVersion(models.Model):
    """An immutable snapshot of a season's task schedule.

    Captured when the planner distributes a schedule (PDF/CSV export) so later
    exports can be compared against it. See ``CONTEXT.md`` ("Schedule Version")
    and ``core/schedule_versions.py`` for the payload shape and capture rules
    (per-season vN numbering, content-hash dedupe against the latest version,
    keep-all retention).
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


class EmailVerificationToken(models.Model):
    """One-time token for email verification, with expiry."""

    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="email_verification_tokens",
    )
    token = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at"]

    def is_valid(self) -> bool:
        """True if the token is unexpired (single-use; deleted on verification)."""
        from django.utils import timezone

        return self.expires_at >= timezone.now()
