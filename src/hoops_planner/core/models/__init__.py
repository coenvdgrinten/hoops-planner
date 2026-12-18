"""Core models for Hoops Planner.

Each model lives in its own module (``team.py``, ``player.py``, ...). Everything
is re-exported here, so ``from hoops_planner.core.models import Game`` keeps
working and the app label (and therefore the migration history) is unchanged by
the split.
"""

from hoops_planner.core.models.email_verification_token import (
    EmailVerificationToken,
)
from hoops_planner.core.models.game import Game
from hoops_planner.core.models.gym_reservation import GymReservation
from hoops_planner.core.models.player import Player
from hoops_planner.core.models.schedule_version import ScheduleVersion
from hoops_planner.core.models.season import Season
from hoops_planner.core.models.site_config import SiteConfig
from hoops_planner.core.models.task import Task, TaskType
from hoops_planner.core.models.task_assignment import TaskAssignment
from hoops_planner.core.models.team import Team

__all__ = [
    "EmailVerificationToken",
    "Game",
    "GymReservation",
    "Player",
    "ScheduleVersion",
    "Season",
    "SiteConfig",
    "Task",
    "TaskAssignment",
    "TaskType",
    "Team",
]
