"""Views for task assignments."""

from rest_framework import viewsets

from hoops_planner.core.models import TaskAssignment
from hoops_planner.core.serializers import TaskAssignmentSerializer


class TaskAssignmentViewSet(viewsets.ModelViewSet):
    queryset = TaskAssignment.objects.all()
    serializer_class = TaskAssignmentSerializer
