"""Regulars who may go either way and have no DraftKings line for the game, while their teammates have one.

A fact to show, from saved lines only: it changes no projection and no pick. On December 25 to 27, 2026, 9 of the 11 such
players sat. Regulars missing from the injury list are left out: 25 of the 26 without a line, who had had one before, played.
"""
import collections

from app import names
from app.bets import feed
from app.injuries import service as injuries
from app.projections import service as projections

ENOUGH = 4  # teammates with a line, or the book hasn't put the team up yet


def regulars(con, night):
    """[{"event", "pid", "name", "team", "minutes", "status", "mates", "as_of"}], most minutes first. "mates" is how
    many teammates have a line and "as_of" when the game's lines were last saved. Empty without a fresh injury list."""
    abbrev, people = names.teams(con), names.players(con)
    games = collections.defaultdict(lambda: (set(), set(), set()))  # event -> its teams, players with a line, save times
    for stat in feed.MARKETS:
        for event, seen, _, home, away, name, *_ in feed.current(con, stat, night)[1]:
            teams, lined, times = games[event]
            teams.update(abbrev.get(side.split()[-1]) for side in (home, away))
            lined.update(people.get(names.plain(name), ()))
            times.add(seen)
    if not games:  # before the models: fitting them takes seconds after a restart
        return []
    missing, listed = projections.train(con)["missing"], injuries.current(con)
    if not missing or not listed:
        return []
    found, called = [], dict(con.execute("select espn_id, name from players"))
    for event, (teams, lined, times) in games.items():
        for team in filter(None, teams):
            known = injuries.about(listed, team, night)
            if not known:
                continue
            mates = sum(missing.team(p) == team for p in lined if p in missing._teams)
            if mates < ENOUGH:
                continue
            for pid, minutes in missing.regulars(team):
                word = known["status"].get(pid)
                if pid not in lined and injuries.is_open(word):
                    found.append({"event": event, "pid": pid, "name": called.get(pid, str(pid)), "team": team,
                                  "minutes": round(minutes), "status": word, "mates": mates, "as_of": max(times)})
    return sorted(found, key=lambda f: -f["minutes"])
