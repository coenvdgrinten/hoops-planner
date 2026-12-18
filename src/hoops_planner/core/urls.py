"""URL patterns for the core API."""

from django.urls import path
from rest_framework.routers import DefaultRouter

from hoops_planner.core import auth_views
from hoops_planner.core.views.assignments import TaskAssignmentViewSet
from hoops_planner.core.views.availability import AvailabilityViewSet
from hoops_planner.core.views.calendar import game_ics
from hoops_planner.core.views.games import GameViewSet
from hoops_planner.core.views.gym_reservations import GymReservationViewSet
from hoops_planner.core.views.players import PlayerViewSet
from hoops_planner.core.views.seasons import SeasonViewSet
from hoops_planner.core.views.seed import seed
from hoops_planner.core.views.site_config import site_config
from hoops_planner.core.views.tasks import TaskViewSet
from hoops_planner.core.views.teams import SettingsViewSet, TeamViewSet

router = DefaultRouter()
router.register(r"seasons", SeasonViewSet)
router.register(r"teams", TeamViewSet)
router.register(r"players", PlayerViewSet)
router.register(r"games", GameViewSet, basename="games")
router.register(r"tasks", TaskViewSet)
router.register(r"assignments", TaskAssignmentViewSet)
router.register(r"settings", SettingsViewSet, basename="settings")
router.register(r"availability", AvailabilityViewSet, basename="availability")
router.register(r"reservations", GymReservationViewSet, basename="reservations")

urlpatterns = [
    path("auth/login/", auth_views.login, name="login"),
    path("auth/logout/", auth_views.logout, name="logout"),
    path("auth/register/", auth_views.register, name="register"),
    path("auth/me/", auth_views.me, name="me"),
    path(
        "auth/password_reset_request/",
        auth_views.password_reset_request,
        name="password_reset_request",
    ),
    path(
        "auth/password_reset_confirm/",
        auth_views.password_reset_confirm,
        name="password_reset_confirm",
    ),
    path(
        "auth/verify_email_request/",
        auth_views.verify_email_request,
        name="verify_email_request",
    ),
    path(
        "auth/verify_email_confirm/",
        auth_views.verify_email_confirm,
        name="verify_email_confirm",
    ),
    path("auth/pending_users/", auth_views.pending_users, name="pending_users"),
    path("auth/approve_user/", auth_views.approve_user, name="approve_user"),
    path("auth/reject_user/", auth_views.reject_user, name="reject_user"),
    path("game_ics/", game_ics, name="game_ics"),
    path("site-config/", site_config, name="site-config"),
    # Development-only: seed demo data (admin + DEBUG). Used by the e2e fixture.
    path("seed/", seed, name="seed"),
] + router.urls
