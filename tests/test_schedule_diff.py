"""Unit tests for the schedule-version diff engine (issue #7).

The diff logic is pure (no Django models), so these tests feed it hand-built
payloads in the exact shape produced by ``schedule_versions.build_payload`` and
assert on the per-member change list. Covers: add / remove / move detection,
reassignment (both members), rescheduled game (all assignees moved), and the
identical-payload empty state.
"""

import copy

from hoops_planner.core.schedule_diff import diff_schedules


def _game(game_id, date="2025-10-01", time="14:00", court="1", opponent="Tantalus",
          location="Den Ekkerman", own_team="Vido X14-1", half="1", game_type="HOME"):
    return {
        "id": game_id,
        "date": date,
        "time": time,
        "court": court,
        "half": half,
        "game_type": game_type,
        "location": location,
        "own_team": {"id": 1, "name": own_team},
        "opponent": opponent,
        "tasks": [],
    }


def _task(task_id, task_type, slot_number=1, player=None):
    """player is (player_id, player_name) or None for an unassigned slot."""
    assignment = None
    if player is not None:
        pid, pname = player
        assignment = {
            "player_id": pid,
            "player_name": pname,
            "team_id": 3,
            "team_name": "Vido X14-1",
        }
    return {
        "id": task_id,
        "task_type": task_type,
        "slot_number": slot_number,
        "optional": False,
        "multiplier": 1.0,
        "needs_replacement": False,
        "assignment": assignment,
    }


def _payload(*games):
    return {"season": {"id": 1, "name": "2025-2026"}, "games": list(games)}


def _add_task(game, task):
    game["tasks"].append(task)
    return game


class TestIdentical:
    def test_no_differences(self):
        g = _add_task(_game(10), _task(100, "REFEREE", player=(7, "Jane Smith")))
        old = _payload(copy.deepcopy(g))
        new = _payload(copy.deepcopy(g))

        result = diff_schedules(old, new)

        assert result["members"] == []
        assert result["summary"] == {"members": 0, "added": 0, "removed": 0, "moved": 0}

    def test_unassigned_unchanged_is_ignored(self):
        g = _add_task(_game(10), _task(100, "REFEREE"))  # nobody assigned
        old = _payload(copy.deepcopy(g))
        new = _payload(copy.deepcopy(g))

        assert diff_schedules(old, new)["members"] == []


class TestAddRemove:
    def test_newly_assigned_task_is_added(self):
        old = _payload(_game(10))  # no tasks
        new_game = _add_task(_game(10), _task(100, "REFEREE", player=(7, "Jane Smith")))
        new = _payload(new_game)

        result = diff_schedules(old, new)

        assert result["summary"]["added"] == 1
        member = result["members"][0]
        assert member["player_name"] == "Jane Smith"
        assert len(member["added"]) == 1
        assert member["added"][0]["task_type"] == "REFEREE"
        assert member["removed"] == []
        assert member["moved"] == []

    def test_removed_assignment_is_removed(self):
        old_game = _add_task(_game(10), _task(100, "REFEREE", player=(7, "Jane Smith")))
        new_game = _add_task(_game(10), _task(100, "REFEREE"))  # now unassigned
        old = _payload(old_game)
        new = _payload(new_game)

        result = diff_schedules(old, new)

        assert result["summary"]["removed"] == 1
        member = result["members"][0]
        assert member["player_name"] == "Jane Smith"
        assert len(member["removed"]) == 1
        assert member["added"] == []

    def test_whole_new_game_adds_for_its_assignee(self):
        old = _payload()
        new_game = _add_task(_game(20, date="2025-11-01"),
                             _task(200, "SCORER", player=(8, "Bob Ray")))
        new = _payload(new_game)

        result = diff_schedules(old, new)

        assert result["summary"]["added"] == 1
        assert result["members"][0]["player_name"] == "Bob Ray"

    def test_deleted_game_removes_for_its_assignee(self):
        old_game = _add_task(_game(20, date="2025-11-01"),
                             _task(200, "SCORER", player=(8, "Bob Ray")))
        old = _payload(old_game)
        new = _payload()

        result = diff_schedules(old, new)

        assert result["summary"]["removed"] == 1
        assert result["members"][0]["player_name"] == "Bob Ray"


class TestMoved:
    def test_rescheduled_game_moves_all_assignees(self):
        g_old = _game(10, date="2025-10-01", time="14:00", court="1")
        g_new = _game(10, date="2025-10-05", time="10:00", court="2")  # same id, new details
        _add_task(g_old, _task(100, "REFEREE", player=(7, "Jane Smith")))
        _add_task(g_old, _task(101, "SCORER", player=(8, "Bob Ray")))
        _add_task(g_new, _task(100, "REFEREE", player=(7, "Jane Smith")))
        _add_task(g_new, _task(101, "SCORER", player=(8, "Bob Ray")))
        old = _payload(g_old)
        new = _payload(g_new)

        result = diff_schedules(old, new)

        # Both members moved; nothing added/removed.
        assert result["summary"]["moved"] == 2
        assert result["summary"]["added"] == 0
        assert result["summary"]["removed"] == 0
        assert result["summary"]["members"] == 2
        for m in result["members"]:
            assert len(m["moved"]) == 1
            mv = m["moved"][0]
            assert mv["old"]["date"] == "2025-10-01"
            assert mv["new"]["date"] == "2025-10-05"

    def test_opponent_change_counts_as_moved(self):
        g_old = _game(10, opponent="Tantalus")
        g_new = _game(10, opponent="Delta BC")
        _add_task(g_old, _task(100, "REFEREE", player=(7, "Jane Smith")))
        _add_task(g_new, _task(100, "REFEREE", player=(7, "Jane Smith")))

        result = diff_schedules(_payload(g_old), _payload(g_new))

        assert result["summary"]["moved"] == 1
        mv = result["members"][0]["moved"][0]
        assert mv["old"]["opponent"] == "Tantalus"
        assert mv["new"]["opponent"] == "Delta BC"

    def test_unchanged_details_do_not_move(self):
        g = _game(10)
        _add_task(g, _task(100, "REFEREE", player=(7, "Jane Smith")))
        old = _payload(copy.deepcopy(g))
        new = _payload(copy.deepcopy(g))

        assert diff_schedules(old, new)["summary"]["moved"] == 0


class TestReassignment:
    def test_reassignment_affects_both_members(self):
        g_old = _game(10)
        g_new = _game(10)
        _add_task(g_old, _task(100, "REFEREE", player=(7, "Jane Smith")))
        _add_task(g_new, _task(100, "REFEREE", player=(8, "Bob Ray")))
        old = _payload(g_old)
        new = _payload(g_new)

        result = diff_schedules(old, new)

        by_name = {m["player_name"]: m for m in result["members"]}
        assert set(by_name) == {"Jane Smith", "Bob Ray"}
        # Outgoing member sees a removal; incoming sees an addition.
        assert len(by_name["Jane Smith"]["removed"]) == 1
        assert by_name["Jane Smith"]["added"] == []
        assert len(by_name["Bob Ray"]["added"]) == 1
        assert by_name["Bob Ray"]["removed"] == []
        assert result["summary"]["added"] == 1
        assert result["summary"]["removed"] == 1
        assert result["summary"]["moved"] == 0


class TestMixedAndGrouping:
    def test_multiple_changes_for_one_member_are_grouped(self):
        old = _payload()
        new_game = _game(10)
        _add_task(new_game, _task(100, "REFEREE", player=(7, "Jane Smith")))
        _add_task(new_game, _task(101, "SCORER", player=(7, "Jane Smith")))
        new = _payload(new_game)

        result = diff_schedules(old, new)

        assert result["summary"]["members"] == 1
        member = result["members"][0]
        assert member["player_name"] == "Jane Smith"
        assert len(member["added"]) == 2

    def test_members_sorted_by_name(self):
        old = _payload()
        g = _game(10)
        _add_task(g, _task(100, "REFEREE", player=(9, "Zoe Last")))
        _add_task(g, _task(101, "SCORER", player=(2, "Ann First")))
        new = _payload(g)

        names = [m["player_name"] for m in diff_schedules(old, new)["members"]]
        assert names == ["Ann First", "Zoe Last"]

    def test_unaffected_members_are_dropped(self):
        # Jane has an unchanged task; Bob gets a new one. Only Bob should appear.
        g_old = _game(10)
        g_new = _game(10)
        _add_task(g_old, _task(100, "REFEREE", player=(7, "Jane Smith")))
        _add_task(g_new, _task(100, "REFEREE", player=(7, "Jane Smith")))
        _add_task(g_new, _task(101, "SCORER", player=(8, "Bob Ray")))
        old = _payload(g_old)
        new = _payload(g_new)

        names = [m["player_name"] for m in diff_schedules(old, new)["members"]]
        assert names == ["Bob Ray"]
