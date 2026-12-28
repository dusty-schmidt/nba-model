"""picks: what the picks page shows: every stored line for a game that has not started.

The projections, chances and the choice of side all come from app/bets; this adds the other side of
each line, where it was first saved, how often each side has won lately, the lines the model won't rate, and, as background, how
the opponent allows players like this one (app/matchups). It also says what "Update all lines" will cost
and how lines moved with it; the update itself is app/bets' own. It only reads.
"""
from app import names, store
from app.archetypes import service as archetypes
from app.bets import feed, unlined
from app.bets import service as bets
from app.config import settings
from app.injuries import watch as injury_watch
from app.matchups import service as matchups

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


def _sides(bet, prices, line, first):
    """The price, chance and value of each side with a price; a line the model can't rate has only prices.
    With an earlier save, "was" is the same side in it, and "move" which way the line went since for a bet
    on that side: bets.direction(), or None when the first save had no price to compare."""
    out = {}
    for side, price in prices.items():
        if price is None:
            continue
        out[side] = {"price": price}
        if bet:
            out[side].update(bet["sides"][side])  # chance, need, gap, value, and what the chance is mixed from: model and book
        if first:
            was, old = first["line"], first[side]
            out[side]["was"] = {"line": was, "price": old}
            out[side]["move"] = None if old is None and was == line else bets.direction(side, was, old, line, price)
    return out


def _night(con, stat, night, abbrev, people):
    """One stat's lines for one night, rated by Best bets where it can."""
    _, lines = feed.current(con, stat, night)
    found = bets.best(stat, night)
    rated = {(b["event"], b["player"], b["line"]): b for b in found["bets"]}
    why = {(u["name"], u["line"]): u["why"] for u in found["unrated"]}
    firsts = feed.first_lines(con, stat, {row[0] for row in lines})
    kept = {(e, p): (side, was) for e, p, side, was in con.execute(
        f"select event_id, player, side, line from {bets.SHOWN} where stat=?", (stat,))}
    rows = []
    for event, seen, tip, home, away, player, line, over, under in lines:
        bet = rated.get((event, player, line))
        if not bet and (player, line) not in why:
            continue  # the game started while the lines were being rated
        ids = people.get(names.plain(player), [])
        first = dict(zip(("at", "line", "over", "under"), firsts[event, player]))
        first = first if first["at"] < seen else None
        picked = kept.get((event, player))
        rows.append({
            "event": event, "stat": stat, "night": night, "tip": tip, "seen": seen, "line": line,
            "home": abbrev.get(home.split()[-1], home), "away": abbrev.get(away.split()[-1], away),
            "pid": bet["pid"] if bet else ids[0] if len(ids) == 1 else None,
            "name": bet["name"] if bet else player, "team": bet["team"] if bet else None,
            "proj": bet["proj"] if bet else None, "side": bet["side"] if bet else None,
            "pick": bool(bet) and bet["value"], "why": None if bet else why[player, line],
            # Why a line with enough of a gap is no pick, if it is older than a status change; and every change since.
            "old": bet["old"] if bet else None, "news": bet["news"] if bet else [],
            # Teammates who may go either way: this side if each plays ("in") and if he sits ("out").
            "ifs": bet["ifs"] if bet else [], "ifs_more": bet["ifs_more"] if bet else 0, "ifs_rest": bet["ifs_rest"] if bet else [],
            "reasons": bet["facts"] if bet else [], "out": bet["out"] if bet else [],
            # When the first copy was saved, if it is not this one; and the pick made on it, if it was the other side.
            "first": first and first["at"],
            "switched": dict(zip(("side", "line"), picked)) if bet and picked and picked[0] != bet["side"] else None,
            "sides": _sides(bet, {"over": over, "under": under}, line, first)})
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
                           "group": None if arch is None else names_.get(arch, "similar players")}


def update(con, night=None):
    """What "Update all lines" will cost for a night, by default the soonest with games still to start. The
    page multiplies, so the cost drops as games start."""
    night, now = night or next(iter(feed.nights(con)), None), feed.stamp(feed.now())
    tips = sorted(c for (c,) in con.execute("select commence from prop_events where commence > ?", (now,))
                  if feed.game_date(c) == night)
    last = con.execute("select max(fetched_at) from prop_fetches where credits_left is not null").fetchone()[0]
    # Credits start again on the 1st (UTC), so what was left last month says nothing.
    known = last is not None and last[:7] == now[:7]
    return {"night": night, "tips": tips, "each": len(feed.MARKETS), "has_key": bool(settings.odds_api_key),
            "credits_left": feed.credits_left(con) if known else None}


def moves(night):
    """What the night's latest update of every stat changed. Of the value picks kept on each player's first
    line, how many lines went toward or away from the pick: since that first line, and since the last save
    before the update. Only lines the update itself got count, so a game that failed is left out.
    "new" counts the lines saved for the first time, which have nothing to be compared with; without any
    "saved_between", the last save before the update was the first, so both comparisons are the same."""
    con = store.connect()
    at, whole = con.execute("select fetched_at, kind = 'all' from prop_fetches where night=? and kind in "
                            "('all', 'part') order by fetched_at desc, rowid desc limit 1",
                            (night,)).fetchone() or (None, None)
    if not at:
        return {"at": None}
    lines, saves = {}, {}
    events = [e for (e,) in con.execute("select distinct event_id from prop_lines where fetched_at=?", (at,))]
    for event, stat, player, seen, *line in con.execute(
            "select event_id, stat, player, fetched_at, line, over_price, under_price from prop_lines "
            f"where event_id in ({','.join('?' * len(events))}) and fetched_at <= ?", (*events, at)):
        lines.setdefault((event, stat, player), {}).setdefault(seen, []).append(line)
        saves.setdefault((event, stat), set()).add(seen)
    new = dict.fromkeys(bets.STATS, 0)
    for (_, stat, _), by in lines.items():
        new[stat] += list(by) == [at]
    out = {"at": at, "new": new, "first": dict.fromkeys(("toward", "away", "same"), 0),
           "last": dict.fromkeys(("toward", "away", "same"), 0), "gone": 0, "saved_between": 0, "picks": []}
    # One night can have picks of two methods, on the day the blend goes live: only the newer ones count, the rest are "left_out".
    methods = [m for (m,) in con.execute(
        f"select distinct method from {bets.SHOWN} where event_id in ({','.join('?' * len(events))})", events)]
    out["method"] = next((m for m in sorted(methods, key=lambda m: m == bets.ALONE)), None)
    out["left_out"] = 0
    for event, stat, player, seen, side, line, price, method in con.execute(
            f"select event_id, stat, player, seen, side, line, price, method from {bets.SHOWN} "
            f"where event_id in ({','.join('?' * len(events))}) and seen < ? order by player", (*events, at)):
        if method != out["method"]:
            out["left_out"] += 1
            continue

        def saved(when):
            """The pick's side as saved then: the line nearest the pick's, if several were up."""
            up = [(n, p) for n, *prices in lines.get((event, stat, player), {}).get(when, ())
                  if (p := prices[side == "under"]) is not None]
            return min(up, key=lambda x: abs(x[0] - line), default=None)

        newest = saved(at)
        if not newest:
            # Not there any more: taken down, unless the update did not get this stat at all.
            out["gone"] += at in saves.get((event, stat), ()) or bool(whole)
            continue
        previous = max(s for s in saves[event, stat] if s < at)
        before = saved(previous)
        out["saved_between"] += previous != seen
        first = bets.direction(side, line, price, *newest)
        last = bets.direction(side, *before, *newest) if before else None
        out["first"][first] += 1
        if last:
            out["last"][last] += 1
        if first != "same" or last not in ("same", None):
            out["picks"].append({
                "event": event, "stat": stat, "name": player, "side": side, "first": first, "last": last,
                "was": {"line": line, "price": price}, "now": dict(zip(("line", "price"), newest)),
                "before": before and dict(zip(("line", "price"), before))})
    return out


def upcoming():
    """Every line for games still to start, soonest first, best value first within a game."""
    con = store.connect()
    news = injury_watch.latest(con)  # read first: anything saved after this is news to the page
    abbrev, people = names.teams(con), names.players(con)
    season = con.execute("select max(season) from game_logs where source='official'").fetchone()[0]
    rows, updated, injuries_as_of, no_line = [], dict.fromkeys(bets.STATS), None, []
    for night in feed.nights(con):
        for stat in bets.STATS:
            found, some = _night(con, stat, night, abbrev, people)
            rows += some
            if some:
                updated[stat] = max(filter(None, (updated[stat], found["as_of"])))
            injuries_as_of = injuries_as_of or found["injuries_as_of"]
        no_line += unlined.regulars(con, night)
    without = {(n["event"], n["pid"]) for n in no_line}
    for r in rows:
        for mate in r["ifs"]:
            mate["no_line"] = (r["event"], mate["pid"]) in without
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
    return {"now": feed.stamp(feed.now()), "season": season, "value": bets.blend.VALUE, "updated": updated,
            "update": update(con), "injuries_as_of": injuries_as_of, "news": news,
            "no_line": no_line, "rows": rows}
