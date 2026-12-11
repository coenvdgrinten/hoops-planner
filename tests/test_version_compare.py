"""API tests for the version-compare endpoint (issue #7).

Exercises ``POST /api/seasons/{id}/versions/compare/`` end to end: resolving
"live" vs saved versions, the per-member diff it returns, and input validation.
The diff *rules* themselves are covered by test_schedule_diff.py; here we check
the wiring (payload resolution + response shape).
"""

import datetime as dt

import pytest

from hoops_planner.core.models import Game, Task, TaskAssignment, TaskType
from hoops_planner.core.schedule_versions import save_version


def _make_game(season, team, **overrides):
    defaults = dict(
        season=season,
        own_team=team,
        opponent="Tantalus",
        game_type=Game.GameType.HOME,
        date=dt.date(2025, 10, 1),
        time=dt.time(14, 0),
        court=Game.Court.COURT_1,
        half=Game.Half.FIRST,
    )
    defaults.update(overrides)
    return Game.objects.create(**defaults)


@pytest.mark.django_db
class TestCompareEndpoint:
    def test_reassignment_shows_both_members(self, api_client, season, team_x14, player):
        game = _make_game(season, team_x14)
        task = Task.objects.create(game=game, task_type=TaskType.REFEREE, slot_number=1)
        TaskAssignment.objects.create(task=task, player=player)
        result = save_version(season)
        assert result.saved and result.version_number == 1

        # Reassign the slot to a different player after v1 was captured.
        other = type(player).objects.create(
            first_name="Bob", last_name="Ray", team=team_x14
        )
        task.assignments.update(player=other)

        res = api_client.post(
            f"/api/seasons/{season.id}/versions/compare/",
            {"from": "v1", "to": "live"},
            format="json",
        )
        assert res.status_code == 200
        body = res.json()
        names = {m["player_name"]: m for m in body["members"]}
        assert set(names) == {player.full_name, other.full_name}
        assert len(names[player.full_name]["removed"]) == 1
        assert len(names[other.full_name]["added"]) == 1
        assert body["summary"] == {"members": 2, "added": 1, "removed": 1, "moved": 0}

    def test_rescheduled_game_is_moved(self, api_client, season, team_x14, player):
        game = _make_game(season, team_x14)
        task = Task.objects.create(game=game, task_type=TaskType.REFEREE, slot_number=1)
        TaskAssignment.objects.create(task=task, player=player)
        assert save_version(season).saved

        # Reschedule the same game (same id, new date/time).
        game.date = dt.date(2025, 10, 5)
        game.time = dt.time(10, 0)
        game.save()

        res = api_client.post(
            f"/api/seasons/{season.id}/versions/compare/",
            {"from": "v1", "to": "live"},
            format="json",
        )
        assert res.status_code == 200
        body = res.json()
        assert body["summary"]["moved"] == 1
        member = body["members"][0]
        assert member["player_name"] == player.full_name
        assert member["moved"][0]["old"]["date"] == "2025-10-01"
        assert member["moved"][0]["new"]["date"] == "2025-10-05"

    def test_identical_states_report_no_differences(self, api_client, season, team_x14, player):
        game = _make_game(season, team_x14)
        task = Task.objects.create(game=game, task_type=TaskType.REFEREE, slot_number=1)
        TaskAssignment.objects.create(task=task, player=player)
        assert save_version(season).saved

        # Live still matches v1 -> comparing v1 against live shows nothing.
        res = api_client.post(
            f"/api/seasons/{season.id}/versions/compare/",
            {"from": "v1", "to": "live"},
            format="json",
        )
        assert res.status_code == 200
        body = res.json()
        assert body["members"] == []
        assert body["summary"] == {"members": 0, "added": 0, "removed": 0, "moved": 0}

    def test_missing_params_returns_400(self, api_client, season):
        res = api_client.post(
            f"/api/seasons/{season.id}/versions/compare/", {}, format="json"
        )
        assert res.status_code == 400

    def test_unknown_version_returns_400(self, api_client, season):
        res = api_client.post(
            f"/api/seasons/{season.id}/versions/compare/",
            {"from": "v99", "to": "live"},
            format="json",
        )
        assert res.status_code == 400

    def test_invalid_reference_returns_400(self, api_client, season):
        res = api_client.post(
            f"/api/seasons/{season.id}/versions/compare/",
            {"from": "banana", "to": "live"},
            format="json",
        )
        assert res.status_code == 400
