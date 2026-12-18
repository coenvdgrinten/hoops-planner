"""Views for teams and per-team staffing settings."""

from rest_framework import status, viewsets
from rest_framework.response import Response

from hoops_planner.core.models import Team
from hoops_planner.core.serializers import TeamSerializer


class TeamViewSet(viewsets.ModelViewSet):
    queryset = Team.objects.all()
    serializer_class = TeamSerializer


class SettingsViewSet(viewsets.ViewSet):
    """Read/update per-team staffing settings."""

    def list(self, request):
        """Return settings for every team."""
        teams = Team.objects.all()
        serializer = TeamSerializer(teams, many=True)
        return Response(serializer.data)

    def update(self, request, pk=None):
        """Update the settings for a single team (pk is the team id)."""
        try:
            team = Team.objects.get(pk=pk)
        except Team.DoesNotExist:
            return Response(
                {"detail": "Unknown team."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = TeamSerializer(team, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
