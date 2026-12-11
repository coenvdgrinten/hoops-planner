"""Diff two schedule-version payloads into a per-member change list (issue #7).

Pure logic — no Django models, no database. It consumes the canonical payload
shape produced by :func:`hoops_planner.core.schedule_versions.build_payload`
(and, for the "live" side, a freshly built payload of the same shape) and
returns a structured, display-ready diff grouped by member.

Why a separate module: the diff rules (add / remove / move detection,
reassignment, rescheduled games) are the heart of the feature and deserve
fast, dependency-free unit tests. Keeping them out of the view layer means the
tests exercise the exact logic the API serves.

Matching model
--------------
A *task slot* is identified by ``(game_id, task_type, slot_number)``. A game
keeps its ``id`` when it is rescheduled (its date/time/court/opponent are
updated in place), so matching on ``game_id`` correctly treats a moved game as
the SAME game — and therefore reports "moved" for everyone assigned to it,
rather than a spurious remove+add pair.

Per slot, comparing the older state to the newer state:

- present in both, same player:
    - game details unchanged  -> no change
    - game details changed    -> **moved** for that player (old -> new)
- present in both, different player (a reassignment):
    - **removed** for the outgoing player, **added** for the incoming one
- present in both, one side unassigned:
    - was assigned, now empty  -> **removed** for the previous player
    - was empty, now assigned  -> **added** for the new player
- only in the newer state       -> **added** (if someone is assigned)
- only in the older state       -> **removed** (if someone was assigned)

Unassigned slots never surface, because the diff is about what changed *for
people*. Members with no changes are dropped from the result.
"""

from __future__ import annotations

from typing import Any

# Game fields that matter to a member's actual obligation. A change to any of
# these is a "move" (e.g. a new date, time, court, venue, or opponent). Team
# renames are deliberately excluded: they don't change what a member does.
_MOVED_FIELDS = ("date", "time", "court", "location", "opponent")


def _task_key(game_id: int, task: dict[str, Any]) -> tuple[int, str, int]:
    """Stable identity for a task slot across versions."""
    return (game_id, task["task_type"], task["slot_number"])


def _assignment_player(task: dict[str, Any]) -> tuple[int, str, int | None, str | None] | None:
    """Return (player_id, player_name, team_id, team_name) or None if unassigned."""
    assignment = task.get("assignment")
    if not assignment:
        return None
    return (
        assignment["player_id"],
        assignment["player_name"],
        assignment.get("team_id"),
        assignment.get("team_name"),
    )


def _task_view(task: dict[str, Any], game: dict[str, Any]) -> dict[str, Any]:
    """A display-ready description of one task in the context of its game."""
    return {
        "task_type": task["task_type"],
        "slot_number": task["slot_number"],
        "date": game["date"],
        "time": game["time"],
        "court": game["court"],
        "location": game["location"],
        "opponent": game["opponent"],
        "own_team": game["own_team"]["name"],
        "half": game["half"],
        "game_type": game["game_type"],
    }


def _game_moved_fields(game: dict[str, Any]) -> tuple[Any, ...]:
    """The subset of game fields used to decide whether a game 'moved'."""
    return tuple(game[f] for f in _MOVED_FIELDS)


def _index_tasks(payload: dict[str, Any]) -> dict[tuple[int, str, int], tuple[dict, dict]]:
    """Map each task slot key to its (task, game) pair for one payload."""
    indexed: dict[tuple[int, str, int], tuple[dict, dict]] = {}
    for game in payload.get("games", []):
        for task in game.get("tasks", []):
            indexed[_task_key(game["id"], task)] = (task, game)
    return indexed


class _MemberBucket:
    """Accumulates added/removed/moved entries for one player."""

    __slots__ = ("player_id", "player_name", "team_id", "team_name", "entries")

    def __init__(self, player: tuple[int, str, int | None, str | None]):
        self.player_id, self.player_name, self.team_id, self.team_name = player
        self.entries: dict[str, list[dict[str, Any]]] = {
            "added": [],
            "removed": [],
            "moved": [],
        }

    @property
    def has_changes(self) -> bool:
        return any(self.entries.values())


def diff_schedules(
    old_payload: dict[str, Any], new_payload: dict[str, Any]
) -> dict[str, Any]:
    """Compare two payloads (older vs newer) and return a per-member diff.

    Returns::

        {
          "members": [
            {
              "player_id": 7, "player_name": "Jane Smith",
              "team_id": 3, "team_name": "Vido X14-1",
              "added":   [<task view>, ...],
              "removed": [<task view>, ...],
              "moved":   [{"old": <view>, "new": <view>}, ...],
            },
            ...
          ],
          "summary": {"members": 2, "added": 3, "removed": 1, "moved": 1}
        }

    Only members with at least one change appear. The list is sorted by member
    name for deterministic output.
    """
    old_tasks = _index_tasks(old_payload)
    new_tasks = _index_tasks(new_payload)
    members: dict[int, _MemberBucket] = {}

    def bucket_for(player: tuple[int, str, int | None, str | None]) -> _MemberBucket:
        pid = player[0]
        b = members.get(pid)
        if b is None:
            b = members[pid] = _MemberBucket(player)
        return b

    for key in set(old_tasks) | set(new_tasks):
        old_entry = old_tasks.get(key)
        new_entry = new_tasks.get(key)

        if old_entry and new_entry:
            old_task, old_game = old_entry
            new_task, new_game = new_entry
            old_player = _assignment_player(old_task)
            new_player = _assignment_player(new_task)
            details_changed = _game_moved_fields(old_game) != _game_moved_fields(new_game)

            if old_player and new_player:
                if old_player[0] == new_player[0]:
                    if details_changed:
                        b = bucket_for(new_player)
                        b.entries["moved"].append(
                            {
                                "old": _task_view(old_task, old_game),
                                "new": _task_view(new_task, new_game),
                            }
                        )
                else:
                    # Reassignment: the slot's occupant changed.
                    bucket_for(old_player).entries["removed"].append(
                        _task_view(old_task, old_game)
                    )
                    bucket_for(new_player).entries["added"].append(
                        _task_view(new_task, new_game)
                    )
            elif old_player and not new_player:
                bucket_for(old_player).entries["removed"].append(
                    _task_view(old_task, old_game)
                )
            elif new_player and not old_player:
                bucket_for(new_player).entries["added"].append(
                    _task_view(new_task, new_game)
                )
            # Both unassigned: no member is affected.

        elif new_entry:
            new_task, new_game = new_entry
            new_player = _assignment_player(new_task)
            if new_player:
                bucket_for(new_player).entries["added"].append(
                    _task_view(new_task, new_game)
                )

        elif old_entry:
            old_task, old_game = old_entry
            old_player = _assignment_player(old_task)
            if old_player:
                bucket_for(old_player).entries["removed"].append(
                    _task_view(old_task, old_game)
                )

    result_members = [
        {
            "player_id": b.player_id,
            "player_name": b.player_name,
            "team_id": b.team_id,
            "team_name": b.team_name,
            "added": b.entries["added"],
            "removed": b.entries["removed"],
            "moved": b.entries["moved"],
        }
        for b in members.values()
        if b.has_changes
    ]
    result_members.sort(key=lambda m: (m["player_name"], m["player_id"]))

    return {
        "members": result_members,
        "summary": {
            "members": len(result_members),
            "added": sum(len(m["added"]) for m in result_members),
            "removed": sum(len(m["removed"]) for m in result_members),
            "moved": sum(len(m["moved"]) for m in result_members),
        },
    }
