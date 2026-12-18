"""Development-only demo data seeding endpoint."""

from django.conf import settings
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from hoops_planner.core.services.demo_seed import seed_demo_data


@api_view(["POST"])
@permission_classes([IsAdminUser])
def seed(request):
    """Seed demo data (admin only, and only when DEBUG is enabled).

    A development convenience so the Playwright e2e fixture — or a human — can
    populate the database over HTTP without needing shell access to the
    backend container. It is disabled entirely outside DEBUG.
    """
    if not settings.DEBUG:
        return Response(
            {"detail": "Seeding is only available in DEBUG mode."},
            status=status.HTTP_403_FORBIDDEN,
        )
    summary = seed_demo_data()
    return Response(summary, status=status.HTTP_201_CREATED)
