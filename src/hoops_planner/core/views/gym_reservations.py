"""Views for gym reservations."""

from rest_framework import viewsets

from hoops_planner.core.models import GymReservation
from hoops_planner.core.serializers import GymReservationSerializer


class GymReservationViewSet(viewsets.ModelViewSet):
    queryset = GymReservation.objects.all()
    serializer_class = GymReservationSerializer

    def get_queryset(self):
        qs = GymReservation.objects.all()
        season = self.request.query_params.get("season")
        if season:
            qs = qs.filter(season_id=season)
        return qs
