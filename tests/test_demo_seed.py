"""Tests for the demo seed fixture's feature examples."""

import pytest

from hoops_planner.core.models import (
    GymReservation,
    ScheduleVersion,
    Season,
    Task,
)
from hoops_planner.core.services.demo_seed import seed_demo_data
from hoops_planner.core.services.schedule_versions import build_payload


@pytest.mark.django_db
def test_seed_demo_includes_reservations_versions_and_replacement():
    summary = seed_demo_data()
    season = Season.objects.get(name="2025-2026")

    assert season.gym_reservations.count() == 4
    assert summary["gym_reservations_created_this_run"] == 4
    assert list(
        ScheduleVersion.objects.filter(season=season).values_list("number", flat=True)
    ) == [1, 2]

    versions = list(ScheduleVersion.objects.filter(season=season))
    assert versions[0].note == "Initial schedule"
    assert versions[1].note == "Replacement requested"
    assert versions[0].payload != versions[1].payload
    assert versions[1].payload == build_payload(season)

    replacement_tasks = Task.objects.filter(game__season=season, needs_replacement=True)
    assert replacement_tasks.count() == 1
    assert not replacement_tasks.get().assignments.exists()
    assert summary["schedule_versions_created_this_run"] == 2
    assert summary["replacement_tasks"] == 1


@pytest.mark.django_db
def test_seed_demo_rebuilds_feature_examples_on_rerun():
    seed_demo_data()
    summary = seed_demo_data()
    season = Season.objects.get(name="2025-2026")

    assert GymReservation.objects.filter(season=season).count() == 4
    assert ScheduleVersion.objects.filter(season=season).count() == 2
    assert Task.objects.filter(game__season=season, needs_replacement=True).count() == 1
    assert summary["schedule_versions_created_this_run"] == 2
