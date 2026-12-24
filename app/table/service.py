"""table: the numbers behind the Players tab's sortable table.

season() is one row per player. night() is what is known about one night's games: who plays, the
model's projections, and DraftKings' lines already stored. A new column starts as a new figure here.
"""
from app import store
from app.bets import feed
from app.bets import service as bets
from app.injuries import service as injuries
from app.matchups import service as matchups
from app.projections import service as projections

STATS = ("pts", "reb", "ast", "fg3m", "stl", "blk", "tov")
TENS = " + ".join(f"({s} >= 10)" for s in ("pts", "reb", "ast", "stl", "blk"))
# DraftKings' NBA fantasy scoring. A triple-double earns the double-double bonus as well.
FANTASY = (f"pts + 0.5*fg3m + 1.25*reb + 1.5*ast + 2*stl + 2*blk - 0.5*tov "
           f"+ 1.5*({TENS} >= 2) + 3*({TENS} >= 3)")


def _seasons(con):
    return [s for (s,) in con.execute(
        "select distinct season from game_logs where source='official' order by 1")]


def _teams(con, season):
    """{player: the team of their latest game that season}."""
    return dict(con.execute(
        "select l.espn_id, t.abbrev from (select espn_id, game_id, opponent, max(game_date) "
        "from game_logs where source='official' and season=? group by espn_id) l "
        "join team_games g on g.game_id=l.game_id join teams t on t.team_id=g.team_id "
        "and t.abbrev != l.opponent", (season,)))


def _round(value, digits):
    return None if value is None else round(value, digits)


def season(year=None):
    """Every player's averages and per-36 rates for one season, by default the newest."""
    con = store.connect()
    seasons = _seasons(con)
    year = year or (seasons[-1] if seasons else None)
    teams = _teams(con, year)
    keys = (*STATS, "dk")
    sums = ", ".join(f"avg({k}), 1.0*sum({k})/nullif(sum(minutes), 0)" for k in keys)
    rows = []
    for pid, name, games, mins, *found in con.execute(
            f"select espn_id, name, count(*), avg(minutes), {sums} from (select l.*, p.name, "
            f"{FANTASY} dk from game_logs l join players p using(espn_id) "
            "where l.source='official' and l.season=?) group by espn_id", (year,)):
        rates = dict(zip(keys, found[1::2]))
        rows.append({
            "pid": pid, "name": name, "team": teams.get(pid), "g": games, "min": _round(mins, 1),
            "avg": {k: _round(v, 1) for k, v in zip(keys, found[::2])},
            "per36": {k: None if v is None else round(36 * v, 1) for k, v in rates.items()},
            "dk_min": _round(rates["dk"], 2)})
    return {"season": year, "seasons": seasons, "rows": rows}


def night(day=None):
    """One night's players, projections and stored lines, by default the next night. Costs nothing."""
    con = store.connect()
    nights = feed.nights(con) or [d for (d,) in con.execute(
        "select min(game_date) from schedule where game_date >= ?", (matchups.today(),)) if d]
    day = day or next(iter(nights), None)
    out = {"night": day, "nights": nights, "players": [],
           "lines": {stat: bets.best(stat, day) for stat in bets.STATS} if day else {}}
    if not day:
        return out
    playing = {team for game in con.execute(
        "select home, away from schedule where game_date=?", (day,)) for team in game}
    pids = [pid for pid, team in _teams(con, _seasons(con)[-1]).items() if team in playing]
    for pid, res in projections.project_many(con, pids, bets.STATS, day).items():
        if res["next"] and not injuries.is_out(res["status"]):
            out["players"].append({
                "pid": pid, "name": res["name"], "team": res["team"], "opp": res["next"]["opp"],
                "ha": res["next"]["ha"], "status": res["status"],
                "proj": {stat: round(s["proj"], 1) for stat, s in res["stats"].items()}})
    return out
