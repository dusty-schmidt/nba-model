"""bets: DraftKings' lines ranked by value, which is the chance of winning a bet minus the chance its price needs to
break even. The chance is the model's mixed with DraftKings' own (blend.py); each bet's "raw" has the model's alone.

A player is rated only when the store has their team in the game the line is for. Others are
listed as unrated, never guessed.
"""
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app import names, store
from app.bets import blend, feed
from app.config import settings
from app.gamelines import service as gamelines
from app.injuries import service as injuries
from app.injuries.history import History
from app.projections import service as projections

STATS = tuple(feed.MARKETS)
RAW_VALUE = 0.03  # of the model alone: it chooses the closing saves and scores the raw picks. What is shown goes by blend.VALUE
FAR_FROM_BOOK = 0.10
AWAY_DAYS = 10
MISSED, BACK = 3, 3  # of the last 10 games, and games since
FRESH = timedelta(hours=1)  # a pick is only kept while its line is this new, never after the fact
FEW_GAMES = 30
NEW_TEAM = 20  # the averages a projection leans on still reach back to the old team
TOLD = 2  # teammates who may go either way, shown with the bet
NAMED = 2  # status changes told in words, the biggest first; all of them are in the bet's "news"

log = logging.getLogger(__name__)


ALONE = "model alone"  # the method of a pick from before the blend

# The value picks as they were shown, each by its own method's cutoff: the model alone until the blend's first pick, the
# blend from then on. Values of two methods are on two scales, so nothing may add them up: go by `method`.
SHOWN = f"""(select event_id, stat, player, seen, side, line, price, method from prop_blends where gap >= {blend.VALUE}
    union all select event_id, stat, player, seen, side, line, price, '{ALONE}' from prop_picks where gap >= {RAW_VALUE}
    and coalesce(recorded, '') < coalesce((select min(recorded) from prop_blends), '9'))"""


def break_even(price):
    """How often a bet at this American price must win to break even."""
    return -price / (100 - price) if price < 0 else 100 / (100 + price)


def _chances(res, stat, line):
    """Chance of winning each side, leaving out pushes on a whole-number line."""
    over = projections.chance_over(res, stat, line)
    under = 1 - projections.chance_over(res, stat, line - 1 if line == int(line) else line)
    total = over + under
    return {"over": over / total, "under": under / total} if total else None


def _sides(chances, prices):
    """What is shown of each side of a line, from the model's chances and both prices. The only place a chance is mixed
    and a value judged: a row, the same bet with a teammate in or out, and a kept pick all come from here."""
    needs = {side: break_even(price) for side, price in prices.items()}
    over = blend.mix(chances["over"], blend.fair(needs["over"], needs["under"]))
    out = {}
    for side, chance in (("over", over), ("under", 1 - over)):
        gap = round(chance - needs[side], 3)
        out[side] = {"chance": round(chance, 3), "need": round(needs[side], 3), "gap": gap, "value": gap >= blend.VALUE,
                     "model": round(chances[side], 3), "book": round(blend.fair(needs[side], sum(needs.values()) - needs[side]), 3)}
    return out


def _minutes_changed(log):
    """The last 3 games' minutes beside the 10 before, in words, when they are well apart."""
    mins = [g["mins"] for g in log]
    recent, before = mins[-3:], mins[-13:-3]
    if len(before) < 5:
        return None
    now3, usual = sum(recent) / len(recent), sum(before) / len(before)
    if 0.8 * usual <= now3 <= 1.25 * usual:
        return None
    return f"{now3:.0f} minutes a game in the last 3, {usual:.0f} in the {len(before)} before"


def _notes(raw, book, res):
    """The old dashboard's warnings; /picks and /admin show _reasons()."""
    notes, log, today = [], res["log"], res["next"]["date"]
    for day in res["pending"]:
        notes.append(f"their {day} game is not counted yet")
    if res["status"]:
        notes.append(f"listed as {res['status']}")
    if res["joined"] is not None and res["joined"] <= NEW_TEAM:
        plural = "" if res["joined"] == 1 else "s"
        notes.append(f"only {res['joined']} game{plural} since joining {res['team']}: "
                     "their role may differ")
    changed = _minutes_changed(log)
    if changed:
        notes.append(changed)
    last = log[-1]["date"][:10]
    if (date.fromisoformat(today) - date.fromisoformat(last)).days > AWAY_DAYS:
        notes.append(f"last played {last}")
    if book is not None and raw["chance"] - book > FAR_FROM_BOOK:
        notes.append(f"far from the book, which says about {book:.0%}: look for news first")
    return notes


def _unsure(mates):
    """A sentence for each word teammates who may sit are listed with; `mates` is [(name, word)]."""
    found = []
    for word in sorted({word for _, word in mates}):
        *some, last = [name for name, w in mates if w == word]
        found.append(f"{', '.join(some) + ' and ' if some else ''}{last} {'are' if some else 'is'} {word} and counted as playing")
    return found


def _reasons(res):
    """What is known about this player that the projection does not count, or has seen little of: short
    facts, whatever the bet's value. The cutoffs are the ones research/gaps.md looked at."""
    found, attended = [], res["attended"]
    for day in res["pending"]:
        found.append(f"their {day} game is not counted yet")
    if injuries.is_unsure(res["status"]):
        found.append(f"{res['status'].lower()}, counted as playing")
    found += _unsure(res["unsure"])
    if attended.count(False) >= MISSED:
        since = attended[::-1].index(False)
        if since == 0:
            gone = attended[::-1].index(True) if True in attended else len(attended)
            if gone >= MISSED:
                found.append(f"missed the last {gone} games")
        elif since <= BACK:
            found.append(f"back for {since} game{'' if since == 1 else 's'} after missing "
                         f"{attended.count(False)} of the last {len(attended)}")
    if res["joined"] is not None and res["joined"] <= NEW_TEAM:
        found.append(f"{res['joined']} game{'' if res['joined'] == 1 else 's'} since joining {res['team']}")
    if len(res["log"]) < FEW_GAMES:
        found.append(f"{len(res['log'])} games of history")
    changed = _minutes_changed(res["log"])
    if changed:
        found.append(changed)
    return found


def _clock(stamp):
    """4:08 PM ET, with the day when it isn't today."""
    then, today = (m.astimezone(ZoneInfo("America/New_York")) for m in (
        datetime.fromisoformat(stamp.replace("Z", "+00:00")), feed.now()))
    day = "" if then.date() == today.date() else f"{then:%b} {then.day}, "
    return f"{day}{then:%I:%M %p} ET".lstrip("0").replace(", 0", ", ")


def _change(c):
    what = "came off the injury list" if not c["now"] else f"was listed as {c['now']}" if not c["was"] else \
        f"went from {c['was']} to {c['now']}"
    after, by = _clock(c["after"]), _clock(c["by"])
    if after[-5:] == by[-5:] and "," not in after + by:  # "between 4:08 and 4:23 PM ET"
        after = after[:-6]
    return f"{c['name']} {what} (between {after} and {by})"


def _news(history, bet, res, seen):
    """What changed on the injury lists since the bet's line was saved, for him and his 15+ minute teammates. If
    one of them went from counted as playing to counted as out, or back, the line is older than what the projection
    knows: it is no value until a newer one is saved."""
    people = {res["pid"]: res["name"], **res["mates"]}
    bet["news"] = [{"name": people[c.pop("pid")], **c}
                   for c in history.changes(res["team"], res["next"]["date"], people, seen)]
    old, rest = ([c for c in bet["news"] if c["counts"] is counts] for counts in (True, False))
    bet["old"], bet["value"] = None, bet["sides"][bet["side"]]["value"] and not old
    said = []
    if old:
        more = f", and {len(old) - NAMED} more changed" if len(old) > NAMED else ""
        bet["old"] = f"line saved at {_clock(seen)}, before {' and '.join(map(_change, old[:NAMED]))}{more}"
        said.append(bet["old"])
    said += [f"since the line was saved, {_change(c)}" for c in rest[:NAMED]]
    bet["facts"] = bet["reasons"]  # for /picks, which words the news itself
    bet["reasons"], bet["notes"] = said + bet["reasons"], said + bet["notes"]


def _either_way(history, bet, res, stat, prices):
    """For the teammates who may still go either way, what the bet looks like if each plays and if he sits, with
    everyone else as counted now: the ones that move it most, at most TOLD. The model counts no teammates for threes.
    "value" says in which of the two the gap is enough; an old line has no value either way. "other_side" is the side
    the bet is not on, where that one has the value instead."""
    found, now = [], res["stats"][stat]
    other_side = "under" if bet["side"] == "over" else "over"
    for mate in res["open"]:
        other = now.get("other", {}).get(mate["pid"])
        if not other:
            continue
        ways = []
        for x in (now, other):
            chances = _chances({**res, "stats": {stat: x}}, stat, bet["line"])
            if not chances:
                break
            sides = _sides(chances, prices)
            its, against = sides[bet["side"]], sides[other_side]
            ways.append({"other_side": other_side if against["value"] else None,
                         "proj": round(x["proj"], 1), "over": sides["over"]["chance"], "chance": its["chance"],
                         "gap": its["gap"], "value": its["value"]})
        if len(ways) < 2:
            continue
        sits = injuries.is_out(mate["word"])
        plays, out = ways[::-1] if sits else ways
        after, by = history.since(res["team"], res["next"]["date"], mate["pid"])
        found.append({"pid": mate["pid"], "name": mate["name"], "status": mate["word"], "after": after, "by": by, "counted": "out" if sits else "in",
                      "in": plays, "out": out, "value": {(True, True): "both", (True, False): "in", (False, True): "out",
                                                         (False, False): None}[plays["value"], out["value"]] if not bet["old"] else None})
    found.sort(key=lambda f: -abs(f["in"]["over"] - f["out"]["over"]))
    bet["ifs"], bet["ifs_more"] = found[:TOLD], max(0, len(found) - TOLD)
    bet["ifs_rest"] = [f["name"] for f in found[TOLD:]]
    # /picks shows those teammates both ways, so its facts leave them out.
    whole, rest = _unsure(res["unsure"]), _unsure([m for m in res["unsure"] if m[0] not in {f["name"] for f in found}])
    if whole:
        at = bet["facts"].index(whole[0])
        bet["facts"] = bet["facts"][:at] + rest + bet["facts"][at + len(whole):]


def _rate(stat, res, tip, line, over, under):
    chances = _chances(res, stat, line)
    prices = {side: price for side, price in (("over", over), ("under", under)) if price is not None}
    if not chances or not prices:
        return None
    needs = {s: break_even(price) for s, price in prices.items()}
    ours = max(prices, key=lambda s: chances[s] - needs[s])
    raw = {"side": ours, "price": prices[ours], "chance": round(chances[ours], 3), "gap": round(chances[ours] - needs[ours], 3)}
    if len(prices) < 2:
        return {"raw": raw, "line": line}  # without DraftKings' own chance there is nothing to blend with
    sides = _sides(chances, prices)
    side = max(prices, key=lambda s: sides[s]["gap"])
    its = sides[side]
    won = [(g[stat] > line) if side == "over" else (g[stat] < line) for g in res["log"][-20:]]
    bet = {"pid": res["pid"], "name": res["name"], "stat": stat, "team": res["team"],
           "opp": res["next"]["opp"], "ha": res["next"]["ha"], "tip": tip, "line": line,
           "side": side, "price": prices[side], "chance": its["chance"], "need": its["need"],
           "gap": its["gap"], "model": its["model"], "book": its["book"], "sides": sides, "raw": raw,
           "proj": round(res["stats"][stat]["proj"], 1),
           "out": [o["name"] for o in res["out"]], "last10": sum(won[-10:]), "last20": sum(won), "games": len(won)}
    bet["notes"], bet["reasons"] = _notes(raw, sides[ours]["book"], res), _reasons(res)
    return bet


def direction(side, line, price, now_line, now_price):
    """Which way a line has moved since a pick: "toward" the pick when the same bet now costs more."""
    up = now_line - line if side == "over" else line - now_line
    change = up or round(break_even(now_price) - break_even(price), 3)
    return "toward" if change > 0 else "away" if change < 0 else "same"


def moved(con, stat, method=blend.METHOD):
    """Of the value picks one method made on first lines, how many lines then moved toward the pick by
    tip-off: {"toward", "away", "same"}, or None before any game has both copies."""
    count = {"toward": 0, "away": 0, "same": 0}
    for event, player, seen, side, line, price in con.execute(
            f"select event_id, player, seen, side, line, price from {SHOWN} where stat=? and method=?", (stat, method)):
        last = con.execute(
            f"select line, {side}_price from prop_lines where event_id=? and stat=? and player=? "
            f"and fetched_at>? and commence<=? and {side}_price is not null "
            "order by fetched_at desc, abs(line-?) limit 1",
            (event, stat, player, seen, feed.stamp(feed.now()), line)).fetchone()
        if last:
            count[direction(side, line, price, *last)] += 1
    return count if sum(count.values()) else None


def keep_picks(con, stat, night):
    """Remember what the model said about each player's first line, or, if that was older than the news about who
    plays, about the next one that isn't. Returns the night's bets."""
    found = best(stat, night)
    since = feed.stamp(feed.now() - FRESH)
    recorded = feed.stamp(feed.now())  # read after the projections, which can take a while
    new = [b for b in found["bets"] + found.pop("one_price") if b["seen"] >= since and not b["old"]]
    for b in new:
        key, raw = (b["event"], stat, b["player"], b["seen"]), b["raw"]
        added = con.execute("insert or ignore into prop_picks (event_id, stat, player, seen, side, line, price, chance, gap, "
                            "recorded) values (?,?,?,?,?,?,?,?,?,?)",
                            (*key, raw["side"], b["line"], raw["price"], raw["chance"], raw["gap"], recorded)).rowcount
        if added and "book" in b:  # only ever on the same line as the raw pick, so that the two can be compared
            con.execute(f"insert or ignore into prop_blends values ({','.join('?' * 14)})", (
                *key, b["side"], b["line"], b["price"], b["model"], b["book"], b["chance"], b["gap"], blend.WEIGHT, blend.METHOD, recorded))
    con.commit()
    return found


def best(stat, night=None):
    """The stored lines for one stat and night (by default the next with games still to start),
    best value first."""
    con = store.connect()
    nights = feed.nights(con)
    night = night or next(iter(nights), None)
    as_of, lines = feed.current(con, stat, night)
    out = {"stat": stat, "has_key": bool(settings.odds_api_key), "night": night, "nights": nights,
           "as_of": as_of, "games": len({row[0] for row in lines}),
           "credits_left": feed.credits_left(con), "cost": feed.cost(con, night),
           "moved": moved(con, stat), "moved_before": moved(con, stat, ALONE), "value": blend.VALUE,
           "injuries_as_of": None, "injuries_from": None, "bets": [], "unrated": [], "one_price": []}
    if not lines:
        return out
    abbrev = names.teams(con)
    people = names.players(con)
    first = feed.first_lines(con, stat, {row[0] for row in lines})
    wanted = {pid for row in lines for pid in people.get(names.plain(row[5]), ())}
    rated = projections.project_many(con, sorted(wanted), (stat,), night)
    told = [r for r in rated.values() if r["injuries_as_of"]]
    if told:
        out["injuries_as_of"] = min(r["injuries_as_of"] for r in told)  # the older, if teams differ
        out["injuries_from"] = " and ".join(sorted({r["injuries_from"] for r in told}, reverse=True))
    history = History(con, min(row[1] for row in lines))
    for event, seen, tip, home, away, name, line, over, under in lines:
        teams = {abbrev.get(home.split()[-1]), abbrev.get(away.split()[-1])}
        ids = people.get(names.plain(name), [])
        res = next((rated[p] for p in ids if p in rated and rated[p]["next"]
                    and {rated[p]["team"], rated[p]["next"]["opp"]} == teams), None)
        sits = res and injuries.is_out(res["status"])
        bet = res and not sits and _rate(stat, res, tip, line, over, under)
        if bet and "book" not in bet:
            changes = history.changes(res["team"], res["next"]["date"], {res["pid"], *res["mates"]}, seen)
            out["one_price"].append({**bet, "event": event, "player": name, "seen": seen, "old": any(c["counts"] for c in changes)})
            out["unrated"].append({"name": name, "line": line, "why": "DraftKings has a price on only one side"})
        elif bet:
            at, was, *prices = first[event, name]
            opened = {"at": at, "line": was, "price": prices[bet["side"] == "under"]}
            bet.update(event=event, player=name, seen=seen, opened=opened if at < seen else None)
            _news(history, bet, res, seen)
            _either_way(history, bet, res, stat, {"over": over, "under": under})
            out["bets"].append(bet)
        else:
            why = "listed as " + res["status"] if sits else \
                "not in the store" if not ids else \
                "too few games" if not any(p in rated for p in ids) else \
                "the store has them on another team or schedule"
            out["unrated"].append({"name": name, "line": line, "why": why})
    out["bets"].sort(key=lambda b: -b["gap"])
    return out


def unkept(con):
    """(stat, night) of new lines without a pick: just saved, or the last try to keep them failed.
    Players who can't be rated never get one, so those are only looked at until the line is old."""
    return sorted({(stat, feed.game_date(tip)) for stat, tip in con.execute(
        "select distinct l.stat, l.commence from prop_lines l left join prop_picks p "
        "on p.event_id=l.event_id and p.stat=l.stat and p.player=l.player "
        "where p.player is null and l.fetched_at >= ? and l.commence > ?",
        (feed.stamp(feed.now() - FRESH), feed.stamp(feed.now())))})


def keep_all():
    """Keep the picks for every new line that has none."""
    con = store.connect()
    for stat, night in unkept(con):
        keep_picks(con, stat, night)


def refresh(stat, night=None):
    """Update everything for one night: every stat's lines and the games' spreads and totals. Returns
    best() for one stat, with "spent" (credits) and "missing" (what could not be updated, in words)."""
    con = store.connect()
    night = night or next(iter(feed.nights(con)), None)
    games = not night or gamelines.refresh(con, night, feed.AGAIN_AFTER)
    try:  # first, so that news from before these lines is not found after them and makes them look old
        injuries.current(con)
    except Exception:
        log.exception("the injury list could not be read before the lines; they are updated all the same")
    spent, missing = feed.fetch(con, night)
    if not games:
        missing.append("Game lines were not updated: ESPN did not answer")
    found = {s: keep_picks(con, s, night) for s in STATS}[stat]
    return {**found, "spent": spent, "missing": missing}
