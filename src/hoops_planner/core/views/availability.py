"""Away-day availability view."""

from typing import TypedDict

from rest_framework import status, viewsets
from rest_framework.response import Response

from hoops_planner.core.models import Game, Player
from hoops_planner.core.serializers import TeamSerializer


class AvailabilityMember(TypedDict):
    """One member entry in the availability view."""

    id: int
    name: str
    is_coach: bool


class AvailabilityViewSet(viewsets.ViewSet):
    """Show, per day, which members are unavailable due to away games.

    An away game for a team makes every member of that team (players and
    coaches) and anyone who coaches that team unavailable for tasks that day.
    This view surfaces that information so planners can see *why* a member
    cannot be assigned.
    """

    def list(self, request):
        season_id = request.query_params.get("season")
        if not season_id:
            return Response(
                {"detail": "Provide a 'season' query parameter."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        away_games = (
            Game.objects.filter(season_id=season_id, game_type=Game.GameType.AWAY)
            .select_related("own_team")
            .order_by("date", "time")
        )
        away_team_ids = {game.own_team_id for game in away_games}
        unavailable_by_team = _unavailable_members_by_team(away_team_ids)

        by_date: dict[str, list[dict[str, object]]] = {}
        for game in away_games:
            members = unavailable_by_team.get(game.own_team_id, [])
            entry = {
                "game_id": game.id,
                "team": TeamSerializer(game.own_team).data,
                "opponent": game.opponent,
                "time": game.time.strftime("%H:%M") if game.time else "",
                "member_count": len(members),
                "members": members,
            }
            by_date.setdefault(str(game.date), []).append(entry)

        data = [
            {"date": date, "away_games": games}
            for date, games in sorted(by_date.items())
        ]
        return Response(data)


def _unavailable_members_by_team(
    team_ids: set[int],
) -> dict[int, list[AvailabilityMember]]:
    """Map each away team's id to the members unavailable for its games.

    A team's away game makes unavailable every member of that team (players
    and coaches) plus anyone who coaches that team. Queried in two batched
    queries (team members, then cross-team coaches) rather than per game,
    and de-duplicated by player id.
    """
    players_by_team: dict[int, list[AvailabilityMember]] = {}
    coaches_by_team: dict[int, list[AvailabilityMember]] = {}

    for player in Player.objects.filter(team_id__in=team_ids).order_by(
        "last_name", "first_name"
    ):
        players_by_team.setdefault(player.team_id, []).append(_member_dict(player))

    # Coaches of a team may belong to a different team; map by coached team.
    for player in (
        Player.objects.filter(coached_teams__id__in=team_ids)
        .distinct()
        .order_by("last_name", "first_name")
    ):
        for team in player.coached_teams.filter(id__in=team_ids):
            coaches_by_team.setdefault(team.id, []).append(_member_dict(player))

    unavailable: dict[int, list[AvailabilityMember]] = {}
    for team_id in team_ids:
        seen: set[int] = set()
        members: list[AvailabilityMember] = []
        for member in players_by_team.get(team_id, []) + coaches_by_team.get(
            team_id, []
        ):
            if member["id"] not in seen:
                seen.add(member["id"])
                members.append(member)
        unavailable[team_id] = members
    return unavailable


def _member_dict(player: Player) -> AvailabilityMember:
    """The member entry shown in the availability view."""
    return {
        "id": player.id,
        "name": player.full_name,
        "is_coach": player.is_coach,
    }
