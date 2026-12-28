"""Add each finished game from ESPN, within minutes of the final buzzer.

The daily files (sdv_pull) only come out the next morning. Until then these rows stand in for
them, under NBA.com's own player and game ids; early_games lists them, and sdv_pull replaces each
once the files have it. Run every 10 minutes by a timer (~/lab/services/nba-model). It asks ESPN
nothing when no scheduled game is missing its result.

A player whose line ESPN has not filled in (a dash for his minutes) does not stop the game: he is left
out, listed in held_players and looked for again each run, until ESPN or the daily files have him.

Usage: python -m app.ingest.results
"""
import signal
import sqlite3
import sys
import urllib.request
from datetime import date, timedelta

from app import jobs, names, store
from app.ingest import sdv_pull as sdv
from app.matchups import service as matchups

DAYS_BACK = 3  # older gaps are the daily pull's to fill
MOST_HELD = 2  # with more players than this unreadable, the box score is not ready: the whole game waits
DASHBOARD = "http://localhost:8000/api/table/night"


def _waiting(con):
    """{day: {(home, away): (game id, season)}} for scheduled games without a result, or with a player held."""
    today = matchups.today()
    since = (date.fromisoformat(today) - timedelta(days=DAYS_BACK)).isoformat()
    out = {}
    for game, season, day, home, away in con.execute(
            "select game_id, season, game_date, home, away from schedule where game_date between ? and ? "
            "and (game_id not in (select game_id from team_games) or game_id in (select game_id from held_players)) "
            "order by game_date", (since, today)):
        out.setdefault(day, {})[home, away] = game, season
    return out


def _player(con, people, name, team):
    """The store's id for a name in a box score, or None if that is not certain."""
    ids = people.get(names.plain(name), [])
    if len(ids) > 1:
        ids = [pid for pid in ids if matchups.current_team(con, pid)[0] == team]
    return ids[0] if len(ids) == 1 else None


def _team_row(stats):
    found = {s["name"]: s["displayValue"] for s in stats}
    return {"fga": float(found["fieldGoalsMade-fieldGoalsAttempted"].split("-")[1]),
            "fta": float(found["freeThrowsMade-freeThrowsAttempted"].split("-")[1]),
            "oreb": float(found["offensiveRebounds"]), "reb": float(found["totalRebounds"]),
            "tov": float(found["turnovers"])}


def _read(raw):
    """One player's minutes and stats, or None if ESPN has not filled them all in."""
    try:
        return {"minutes": float(raw["MIN"]), **sdv.read_line(raw)}
    except (TypeError, ValueError):
        return None


def _points(raw):
    """Points for the check against the final score; ones that cannot be read count as none."""
    try:
        return float(raw["PTS"])
    except (TypeError, ValueError):
        return 0


def _rows(con, summary, sides, game, season, day, abbrev, people):
    """(game_logs rows, team_games rows, names not in the store, {id: name} of the players held), or
    None while the box score does not add up to the final score or too much of it cannot be read."""
    players, teams, unknown, held, unread = [], [], [], {}, 0
    boxes = {abbrev(t["team"]): t["statistics"][0] for t in summary["boxscore"]["players"]}
    totals = {abbrev(t["team"]): t["statistics"] for t in summary["boxscore"]["teams"]}
    for where, other in (("home", "away"), ("away", "home")):
        (team, score), (opponent, theirs) = sides[where], sides[other]
        lines = [(a["athlete"]["displayName"], dict(zip(boxes[team]["names"], a["stats"])))
                 for a in boxes[team]["athletes"] if a["stats"]]
        if sum(_points(raw) for _, raw in lines) != score:
            return None
        info = {"game_id": game, "season": season, "game_date": day,
                "home_away": "H" if where == "home" else "A"}
        won = "W" if score > theirs else "L"
        for name, raw in lines:
            pid, read = _player(con, people, name, team), _read(raw)
            unread += read is None
            if pid is None:
                unknown.append(name)
                continue
            if read is None:
                held[pid] = name
                continue
            row = {"espn_id": pid, **info, "source": "official", "season_type": "Regular Season",
                   "opponent": opponent, "result": won, **read}
            sdv.percentages(row)
            players.append(row)
        teams.append({"team_id": con.execute("select team_id from teams where abbrev=?", (team,)).fetchone()[0],
                      **info, "matchup": f"{team} {'vs.' if where == 'home' else '@'} {opponent}",
                      "wl": won, "pts": score, **_team_row(totals[team])})
    return None if unread > MOST_HELD else (players, teams, unknown, held)


def run(con):
    """Add every finished game the store lacks, and players held back before. Returns how many games changed."""
    waiting = _waiting(con)
    if not waiting:
        return 0
    added = 0
    nicknames, people = names.teams(con), names.players(con)

    def abbrev(team):
        return nicknames.get(team["displayName"].split()[-1])

    for day, games in waiting.items():
        for event in sdv.finished(day):
            sides = {c["homeAway"]: (abbrev(c["team"]), float(c["score"]))
                     for c in event["competitions"][0]["competitors"]}
            title = f"{sides['away'][0]} @ {sides['home'][0]}, {day}"
            if (sides["home"][0], sides["away"][0]) not in games:
                continue
            game, season = games[sides["home"][0], sides["away"][0]]
            found = _rows(con, sdv.summary(event), sides, game, season, day, abbrev, people)
            if found is None:
                print(f"{title}: the box score does not add up yet, left for the next run", flush=True)
                continue
            players, teams, unknown, held = found
            before = {pid for (pid,) in con.execute("select espn_id from held_players where game_id=?", (game,))}
            if before:  # the rest of the game is in already
                players, teams, unknown = [row for row in players if row["espn_id"] in before], [], []
            con.execute("delete from held_players where game_id=?", (game,))
            con.executemany("insert into held_players values (?, ?)", [(game, pid) for pid in held])
            for row in players:
                store.upsert_game(con, row)
            for row in teams:
                store.upsert_team_game(con, row)
            con.execute("insert or ignore into early_games values (?)", (game,))
            con.commit()
            added += bool(players)
            print(f"{title}: added {len(players)} players" + (
                f"; new to the store, left for the daily pull: {', '.join(unknown)}" if unknown else "") + (
                f"; no full line from ESPN yet, looked for again each run: {', '.join(held.values())}" if held else ""),
                flush=True)
    return added


def work():
    try:
        store.backup()
    except (sqlite3.Error, OSError) as error:
        jobs.failed(f"no fresh copy of the store for the backup: {error}")
    if run(store.connect()):
        try:  # so the dashboard refits now, not when the owner opens it
            urllib.request.urlopen(DASHBOARD, timeout=120).read()
        except OSError:
            pass  # run by hand outside the container


if __name__ == "__main__":
    signal.alarm(240)  # the timer gives up after 5 minutes, but can only stop `docker exec`, not this
    sys.exit(jobs.run("results", work))
