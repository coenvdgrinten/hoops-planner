"""Site-wide configuration endpoint."""

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from hoops_planner.core.models import SiteConfig


@api_view(["GET", "PUT"])
@permission_classes([AllowAny])
def site_config(request):
    """Get or update site-wide configuration.

    GET is public so the login screen can show the club name before auth;
    PUT requires an authenticated user (checked explicitly).
    """
    config = SiteConfig.load()
    if request.method == "GET":
        return Response(
            {
                "club_name": config.club_name,
                "gym_game_duration_minutes": config.gym_game_duration_minutes,
                "gym_margin_before_minutes": config.gym_margin_before_minutes,
                "gym_margin_after_minutes": config.gym_margin_after_minutes,
            }
        )
    if not request.user.is_authenticated:
        return Response(
            {"detail": "Authentication required."},
            status=status.HTTP_403_FORBIDDEN,
        )
    update_fields = []
    if "club_name" in request.data:
        config.club_name = request.data["club_name"].strip()[:100]
        update_fields.append("club_name")
    if "gym_game_duration_minutes" in request.data:
        val = int(request.data["gym_game_duration_minutes"])
        config.gym_game_duration_minutes = val  # ty: ignore[invalid-assignment]
        update_fields.append("gym_game_duration_minutes")
    if "gym_margin_before_minutes" in request.data:
        val = int(request.data["gym_margin_before_minutes"])
        config.gym_margin_before_minutes = val  # ty: ignore[invalid-assignment]
        update_fields.append("gym_margin_before_minutes")
    if "gym_margin_after_minutes" in request.data:
        config.gym_margin_after_minutes = int(request.data["gym_margin_after_minutes"])  # ty: ignore[invalid-assignment]
        update_fields.append("gym_margin_after_minutes")
    config.save(update_fields=update_fields)
    return Response(
        {
            "club_name": config.club_name,
            "gym_game_duration_minutes": config.gym_game_duration_minutes,
            "gym_margin_before_minutes": config.gym_margin_before_minutes,
            "gym_margin_after_minutes": config.gym_margin_after_minutes,
        }
    )
