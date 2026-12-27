"""matchups: what an opponent allows, compared with what each player usually does.

For every game against the opponent, the player's number is set beside their own average in the
rest of that season's games. That takes out who happened to play the team. The player being
looked at is left out of every figure. Only games of 10+ minutes count, from players with at
least 5 other games. research/opptest.py measured how much this predicts: very little, and only
for points and rebounds. The projection card applies that small effect; this view is the detail.
"""
import collections
from datetime import datetime
from zoneinfo import ZoneInfo

from app import store
from app.hits.service import STATS, _season

MIN_MINUTES = 10
MIN_OTHER_GAMES = 5
# versus(): fewer games or players than ENOUGH gives no number; fewer than PLENTY is called a small sample.
ENOUGH = (8, 5)
PLENTY = (20, 10)


def today():
    """NBA dates are Eastern, and the container's clock is UTC."""
    return datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def current_team(con, pid):
    """(team, date) from the player's latest game: the side of it that is not the opponent."""
    last = con.execute(
        "select game_id, opponent, substr(game_date, 1, 10) from game_logs "
        "where espn_id=? and source='official' order by game_date desc limit 1", (pid,)).fetchone()
    if not last:
        return None, None
    row = con.execute(
        "select t.abbrev from team_games g join teams t using(team_id) "
        "where g.game_id=? and t.abbrev != ?", (last[0], last[1])).fetchone()
    return (row[0] if row else None), last[2]


def pending(con, team, before):
    """Dates of the team's games before this one whose results are not in the store yet."""
    return [day for (day,) in con.execute(
        "select game_date from schedule where (home=:t or away=:t) and game_date<:d "
        "and game_date > (select coalesce(max(game_date), '') from team_games join teams using(team_id) "
        "where abbrev=:t) order by 1", {"t": team, "d": before})]


def next_game(con, team, on=None):
    """The team's next game, or its game on that date; None without one."""
    row = con.execute(
        "select game_date, home, away from schedule where (home=:t or away=:t) and game_date>=:d "
        "and (:on is null or game_date=:on) "
        "and game_id not in (select game_id from team_games) order by game_date limit 1",
        {"t": team, "d": today(), "on": on}).fetchone()
    if not row:
        return None
    date, home, away = row
    return {"date": date, "opp": away if home == team else home, "ha": "H" if home == team else "A"}


def archetype(con, pid):
    row = con.execute("select arch from player_archetypes where espn_id=?", (pid,)).fetchone()
    return row[0] if row else None


def _summary(games):
    if not games:
        return {"games": 0, "diff": None, "above": None}
    return {"games": len(games),
            "diff": round(sum(g["value"] - g["usual"] for g in games) / len(games), 2),
            "above": round(sum(g["value"] > g["usual"] for g in games) / len(games), 3)}


def _season_games(con, season, stat, skip):
    """Every counted game of the season with the player's usual figure beside it."""
    rows = con.execute(
        f"select l.espn_id, p.name, a.arch, l.opponent, substr(l.game_date, 1, 10), l.{stat} "
        "from game_logs l join players p using(espn_id) "
        "left join player_archetypes a using(espn_id) "
        f"where l.source='official' and l.season=? and l.minutes>=? and l.{stat} is not null "
        "and l.espn_id != ?", (season, MIN_MINUTES, skip)).fetchall()
    total = collections.defaultdict(lambda: [0.0, 0])
    for pid, _, _, _, _, value in rows:
        total[pid][0] += value
        total[pid][1] += 1
    return [{"name": name, "arch": arch, "opp": opp, "date": date, "value": int(value),
             "usual": (total[pid][0] - value) / (total[pid][1] - 1)}
            for pid, name, arch, opp, date, value in rows
            if total[pid][1] > MIN_OTHER_GAMES]


def faced(con, season, before):
    """Every counted game of the season before a date, for versus()."""
    return [dict(zip(("pid", "name", "arch", "opp", "mins", *STATS), row)) for row in con.execute(
        f"select l.espn_id, p.name, a.arch, l.opponent, l.minutes, {', '.join('l.' + s for s in STATS)} "
        "from game_logs l join players p using(espn_id) left join player_archetypes a using(espn_id) "
        "where l.source='official' and l.season=? and l.minutes>=? and substr(l.game_date, 1, 10)<?",
        (season, MIN_MINUTES, before))]


def versus(games, stat, opp, arch, skip):
    """What players of one archetype (everyone, for None) did against a team, per 36 minutes and per
    game, beside what the same players do against everyone else. `games` is faced()'s; `skip` is the
    player being looked at. "usual" gives each player their own rate for the minutes they played in those
    games, so neither who faced the team nor how long they played moves it. "chance": the gap is
    within two standard errors, so luck alone could explain it."""
    other = collections.defaultdict(lambda: [0.0, 0.0, 0])  # against everyone else: total, minutes, games
    against = []
    for g in games:
        if g["pid"] == skip or g[stat] is None or (arch is not None and g["arch"] != arch):
            continue
        if g["opp"] == opp:
            against.append(g)
        else:
            t = other[g["pid"]]
            t[0], t[1], t[2] = t[0] + g[stat], t[1] + g["mins"], t[2] + 1
    against = [g for g in against if other[g["pid"]][2] >= MIN_OTHER_GAMES]
    played = collections.Counter()
    for g in against:
        played[g["name"]] += other[g["pid"]][1] + g["mins"]
    n, people = len(against), len({g["pid"] for g in against})
    out = {"opp": opp, "games": n, "players": people, "who": [name for name, _ in played.most_common(3)],
           "enough": n >= ENOUGH[0] and people >= ENOUGH[1], "small": n < PLENTY[0] or people < PLENTY[1]}
    if not out["enough"]:
        return out
    rate = {g["pid"]: other[g["pid"]][0] / other[g["pid"]][1] for g in against}
    each = {g["pid"]: other[g["pid"]][0] / other[g["pid"]][2] for g in against}
    mins, gaps = sum(g["mins"] for g in against), [g[stat] - rate[g["pid"]] * g["mins"] for g in against]
    mean = sum(gaps) / n
    error = (sum((x - mean) ** 2 for x in gaps) / (n - 1) / n) ** 0.5
    return {**out, "per36": round(36 * sum(g[stat] for g in against) / mins, 1),
            "usual36": round(36 * sum(rate[g["pid"]] * g["mins"] for g in against) / mins, 1),
            "each": round(sum(g[stat] for g in against) / n, 1),
            "usual_each": round(sum(each[g["pid"]] for g in against) / n, 1), "chance": abs(mean) <= 2 * error}


def card(pid, stat, opp=None):
    """The matchup for one player and stat. None for an unknown player; ValueError for a team
    that does not exist. With no opponent given, the next one on the schedule."""
    con = store.connect()
    player = con.execute("select name from players where espn_id=?", (pid,)).fetchone()
    if not player:
        return None
    teams = sorted(r[0] for r in con.execute("select abbrev from teams"))
    if opp and opp not in teams:
        raise ValueError(f"no team {opp}")
    team, team_as_of = current_team(con, pid)
    upcoming = next_game(con, team) if team else None
    opp = opp or (upcoming["opp"] if upcoming else None)
    arch = archetype(con, pid)
    group = None
    if arch is not None:
        group = {"arch": arch, "members": [r[0] for r in con.execute(
            "select p.name from player_archetypes a join players p using(espn_id) "
            "where a.arch=? and a.espn_id!=? order by a.ref_minutes desc limit 4", (arch, pid))]}
    out = {"pid": pid, "name": player[0], "stat": stat, "team": team, "team_as_of": team_as_of,
           "next": upcoming, "opp": opp, "teams": teams, "group": group, "seasons": []}
    current = con.execute(
        "select max(season) from game_logs where source='official'").fetchone()[0]
    for season in (current, current - 1) if opp and current else ():
        games = _season_games(con, season, stat, pid)
        mine = [g for g in games if arch is not None and g["arch"] == arch]
        allowed = [g for g in mine if g["opp"] == opp]
        out["seasons"].append({
            "label": _season(season),
            "group": _summary(allowed) if group else None,
            "group_league": _summary(mine) if group else None,
            "everyone": _summary([g for g in games if g["opp"] == opp]),
            "games": [{"date": g["date"], "name": g["name"], "value": g["value"],
                       "usual": round(g["usual"], 1)}
                      for g in sorted(allowed, key=lambda g: (g["date"], g["name"]))]})
    for season in out["seasons"]:
        season["games"].sort(key=lambda g: g["date"], reverse=True)
    return out
