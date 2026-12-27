"""picks: what the picks page shows: every stored line for a game that has not started.

The projections, chances and the choice of side all come from app/bets; this adds the other side of
each line, how often each side has won lately, the lines the model won't rate, and, as background, how
the opponent allows players like this one (app/matchups). It only reads.
"""
from app import names, store
from app.archetypes import service as archetypes
from app.bets import feed
from app.bets import service as bets
from app.matchups import service as matchups
from app.projections import service as projections

LAST = (10, 5)


def count(values, line):
    """How often each side of `line` won. Landing exactly on it returns the bet, so a push is neither
    a win nor one of the `games` a hit rate is out of."""
    over, under = sum(v > line for v in values), sum(v < line for v in values)
    return {"over": over, "under": under, "push": len(values) - over - under, "games": over + under}


def hits(games, line, season):
    """count() for each period, from games newest first. "Last N" reaches back into last season, and
    has fewer games when the player does."""
    return {"season": count([g["value"] for g in games if g["season"] == season], line),
            **{f"last{n}": count([g["value"] for g in games[:n]], line) for n in LAST}}


def _logs(con, pids):
    """{player: games, newest first}. A game the player never got into is not one."""
    logs = {pid: [] for pid in pids}
    for pid, day, season, opp, ha, *stats in con.execute(
            f"select espn_id, game_date, season, opponent, home_away, {', '.join(bets.STATS)} from game_logs "
            f"where source='official' and minutes > 0 and espn_id in ({','.join('?' * len(logs))}) "
            "order by game_date desc, game_id desc", list(logs)):
        logs[pid].append({"date": day[:10], "season": season, "opp": opp, "ha": ha, **dict(zip(bets.STATS, stats))})
    return logs


def _sides(bet, prices):
    """The price, chance and value of each side with a price; a line the model can't rate has only prices."""
    out = {}
    for side, price in prices.items():
        if price is None:
            continue
        out[side] = {"price": price}
        if bet:
            chance = bet["chance"] if side == bet["side"] else round(1 - bet["chance"], 3)
            gap = bet["gap"] if side == bet["side"] else round(chance - bets.break_even(price), 3)
            out[side].update(chance=chance, need=round(bets.break_even(price), 3), gap=gap)
    return out


def _night(con, stat, night, abbrev, people):
    """One stat's lines for one night, rated by Best bets where it can."""
    _, lines = feed.current(con, stat, night)
    found = bets.best(stat, night)
    rated = {(b["event"], b["player"], b["line"]): b for b in found["bets"]}
    why = {(u["name"], u["line"]): u["why"] for u in found["unrated"]}
    rows = []
    for event, seen, tip, home, away, player, line, over, under in lines:
        bet = rated.get((event, player, line))
        if not bet and (player, line) not in why:
            continue  # the game started while the lines were being rated
        ids = people.get(names.plain(player), [])
        rows.append({
            "event": event, "stat": stat, "night": night, "tip": tip, "seen": seen, "line": line,
            "home": abbrev.get(home.split()[-1], home), "away": abbrev.get(away.split()[-1], away),
            "pid": bet["pid"] if bet else ids[0] if len(ids) == 1 else None,
            "name": bet["name"] if bet else player, "team": bet["team"] if bet else None,
            "proj": bet["proj"] if bet else None, "side": bet["side"] if bet else None,
            "pick": bool(bet) and bet["gap"] >= bets.VALUE, "why": None if bet else why[player, line],
            "notes": bet["notes"] if bet else [], "out": bet["out"] if bet else [],
            "opened": bet["opened"] if bet else None,
            "sides": _sides(bet, {"over": over, "under": under})})
    return found, rows


def _versus(con, rows, season):
    """Give each rated row what the opponent allows players of the same archetype. A player without one
    (they are fitted on 2024-25, so newer players have none) gets everyone's numbers, and "group" is None."""
    kinds, names_ = dict(con.execute("select espn_id, arch from player_archetypes")), {}
    if kinds:
        try:
            names_ = archetypes.plurals()
        except OSError:  # no archetypes_2025.json beside the store
            pass
    teams = dict(con.execute("select abbrev, name from teams"))
    games = {night: matchups.faced(con, season, night) for night in {r["night"] for r in rows}}
    for r in rows:
        r["versus"] = None
        if r["team"]:
            arch, opp = kinds.get(r["pid"]), r["home"] if r["team"] == r["away"] else r["away"]
            r["versus"] = {**matchups.versus(games[r["night"]], r["stat"], opp, arch, r["pid"]),
                           "place": matchups.place(teams[opp]),
                           "group": None if arch is None else names_.get(arch, "similar players"),
                           "counted": r["stat"] in projections.OPPONENT_K}


def upcoming():
    """Every line for games still to start, soonest first, best value first within a game."""
    con = store.connect()
    abbrev, people = names.teams(con), names.players(con)
    season = con.execute("select max(season) from game_logs where source='official'").fetchone()[0]
    rows, updated, injuries_as_of = [], dict.fromkeys(bets.STATS), None
    for night in feed.nights(con):
        for stat in bets.STATS:
            found, some = _night(con, stat, night, abbrev, people)
            rows += some
            if some:
                updated[stat] = max(filter(None, (updated[stat], found["as_of"])))
            injuries_as_of = injuries_as_of or found["injuries_as_of"]
    _versus(con, rows, season)
    logs = _logs(con, {r["pid"] for r in rows if r["pid"]})
    for r in rows:
        # Only games before this one's Eastern date, whatever has been added since.
        games = [{**g, "value": int(g[r["stat"]])} for g in logs.get(r["pid"], []) if g["date"] < r["night"]]
        r["hits"] = hits(games, r["line"], season)
        this = [g for g in games if g["season"] == season]
        r["values"] = {"season": [g["value"] for g in this], "last10": [g["value"] for g in games[:10]]}
        r["recent"] = [{k: g[k] for k in ("date", "opp", "ha", "value")} for g in games[:10]]
    rows.sort(key=lambda r: (r["tip"], r["event"], -max((s.get("gap", -1) for s in r["sides"].values()), default=-1)))
    return {"now": feed.stamp(feed.now()), "season": season, "value": bets.VALUE, "updated": updated,
            "injuries_as_of": injuries_as_of, "rows": rows}
