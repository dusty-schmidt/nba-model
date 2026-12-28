"""The scorecard: every pick the model made on a line, scored once its game is over.

prop_picks holds what the model said when a line was first saved, so nothing here is worked out with
hindsight. Results are read from the store each time: a stat corrected later corrects the score.
A pick is a bet only if its value was RAW_VALUE or more. Every line, bet or not, tests whose odds were
closer: the average squared miss (Brier score) of the model's chance and of DraftKings' without its cut.

Beside the model are two made-up bettors, one taking every over and one every under, on the same saved
lines. A pick made after its game began, or marked `excluded` in the store, counts nowhere, and its line is
taken from them too. A line only one of them could take, or whose player the store doesn't know, is left out for both.

A third takes only the value picks the market then agreed with: the first copy saved before the game in which the
number, or DraftKings' own chance of it, had clearly moved toward the pick, at that copy's line and price.

All of that is about the model alone, whose picks prop_picks keeps. The picks shown now use its chance mixed with DraftKings'
(blend.py, prop_blends). `blend` in the card is their own record, from their first night, beside the model alone's on the same lines.
"""
import collections

from app import names, store
from app.bets import blend, feed
from app.bets.service import STATS, RAW_VALUE, break_even

MOVE = 0.03  # a smaller change in DraftKings' chance, at the same number, is not a clear move
SIZES = ((0.03, 0.05, "3 to 5"), (0.05, 0.10, "5 to 10"), (0.10, 9, "10 and up"))


def _lines(con):
    """One saved line per player, stat and game, on every game the model has judged: the one its pick
    was made on, or the first saved where it made none. (event, when it was saved, tip, home, away, stat, player, line, over
    price, under price, side, chance, gap, recorded, why it is left out); the last five are None without a pick."""
    found = {}
    for line in con.execute(
            "select l.event_id, l.fetched_at, l.commence, l.home, l.away, l.stat, l.player, l.line, l.over_price, "
            "l.under_price, k.side, k.chance, k.gap, k.recorded, coalesce(k.excluded, case when "
            "k.recorded >= coalesce(s.start, l.commence) then case when s.seen >= s.start "
            "then 'made after the game began' else 'made after the scheduled start' end end) "
            "from prop_lines l left join prop_picks k "
            "on k.event_id=l.event_id and k.stat=l.stat and k.player=l.player "
            "left join prop_starts s on s.event_id=l.event_id "
            "where l.event_id in (select event_id from prop_picks) "
            "and (k.seen is null or (l.fetched_at=k.seen and l.line=k.line)) "
            "order by l.fetched_at, l.rowid"):
        found.setdefault((line[0], line[5], line[6]), line)
    return found.values()


def _copies(con):
    """{(event, stat, player): [(when saved, line, over price, under price)]}, oldest first, from before the
    game began: the real start once the odds feed has given it, the scheduled one until then."""
    found = collections.defaultdict(list)
    for event, stat, player, *copy in con.execute(
            "select l.event_id, l.stat, l.player, l.fetched_at, l.line, l.over_price, l.under_price "
            "from prop_lines l left join prop_starts s on s.event_id=l.event_id "
            "where l.fetched_at < coalesce(s.start, l.commence) order by l.fetched_at, l.rowid"):
        found[event, stat, player].append(copy)
    return found


def _fair(side, over, under):
    """DraftKings' chance of a side without its cut, or None with a price on only one side."""
    if over is None or under is None:
        return None
    over, under = break_even(over), break_even(under)
    return (over if side == "over" else under) / (over + under)


def moved_to(side, first, later):
    """The first of the later copies whose line had clearly moved toward a side, as (line, price), or None.
    `first` and each copy are (line, over price, under price)."""
    was = _fair(side, *first[1:])
    for line, over, under in later:
        price, now = over if side == "over" else under, _fair(side, over, under)
        if line != first[0]:
            toward = (line > first[0]) == (side == "over")
        else:
            toward = was is not None and now is not None and round(now - was, 4) >= MOVE
        if toward and price is not None:
            return line, price
    return None


def _games(con):
    """{(date, home, away): game id} for the finished games."""
    return {(day, home, away): game for game, day, home, away in con.execute(
        "select game_id, game_date, home, away from schedule "
        "where game_id in (select game_id from team_games)")}


def _tally(bets):
    """Bets that were decided: how many won, how many the prices needed, how many the model
    expected, and what one unit on each made."""
    return {"n": len(bets), "won": sum(b["result"] == "won" for b in bets),
            "needed": round(sum(b["need"] for b in bets), 1),
            "expected": round(sum(b["chance"] for b in bets), 1),
            "units": round(sum(b["units"] for b in bets), 2)}


def _settle(side, line, price, actual):
    """(result, units won) of a one-unit bet."""
    if actual is None:
        return "sat out", 0
    if actual == line:
        return "push", 0
    return ("won", 1 / break_even(price) - 1) if (actual > line) == (side == "over") else ("lost", -1)


def _record(label, bets):
    """A bettor's record. Bets returned (sat out or a push) are not in what the prices needed."""
    decided = [b for b in bets if b["result"] in ("won", "lost")]
    won = sum(b["result"] == "won" for b in decided)
    return {"label": label, "bets": len(bets), "won": won, "lost": len(decided) - won,
            "returned": len(bets) - len(decided), "needed": round(sum(b["need"] for b in decided), 1),
            "units": round(sum(b["units"] for b in decided), 2)}


def _split(bets, key, labels):
    found = [_record(label, [b for b in bets if b[key] == label]) for label in labels]
    return [g for g in found if g["bets"]]


def _bettor(label, bets):
    return {**_record(label, bets), "stat": _split(bets, "stat", STATS)}


def _group(bets, key, labels):
    found = [{"label": label, **_tally([b for b in bets if key(b) == label])} for label in labels]
    return [g for g in found if g["n"]]


def _size(bet):
    return next(label for low, high, label in SIZES if low <= bet["gap"] < high)


def _blended(mixed, bets, beside, tests, waiting, con):
    """The record of the picks by the blended chance, or None before the first."""
    if not mixed:
        return None

    def whole(label, some):
        done = [b for b in some if b["result"] in ("won", "lost")]
        return {**_bettor(label, some), "expected": round(sum(b["chance"] for b in done), 1),
                "side": _split(some, "side", ("over", "under"))}

    miss = [round(sum(t[k] for t in tests) / len(tests), 4) if tests else None for k in range(3)]
    return {"since": feed.game_date(con.execute("select min(commence) from prop_lines where event_id in "
                                                "(select event_id from prop_blends)").fetchone()[0]),
            "weight": blend.WEIGHT, "method": blend.METHOD, "value": blend.VALUE, "waiting": waiting, **whole("blended picks", bets),
            "model_alone": whole("model's picks on the same lines", beside),
            "lines": {"n": len(tests), "blend_miss": miss[0], "model_miss": miss[1], "book_miss": miss[2]},
            "picks": sorted(bets, key=lambda b: (b["night"], b["gap"]), reverse=True)}


def card():
    con = store.connect()
    abbrev, people, games = names.teams(con), names.players(con), _games(con)
    copies, market, no_later = _copies(con), [], 0
    bets, blind, waiting, left_out, misses = [], {"over": [], "under": []}, 0, 0, []
    mixed = {(event, stat, player): what for event, stat, player, *what in con.execute(
        "select event_id, stat, player, side, price, raw, book, chance, gap from prop_blends")}
    blends, beside, tests, unsettled = [], [], [], 0
    excluded, held = collections.Counter(), set(con.execute("select game_id, espn_id from held_players"))
    for event, seen, tip, home, away, stat, player, line, over, under, side, chance, gap, recorded, why in _lines(con):
        night = feed.game_date(tip)
        game = games.get((night, abbrev.get(home.split()[-1]), abbrev.get(away.split()[-1])))
        if why:
            excluded[night, f"{away.split()[-1]} at {home.split()[-1]}", why] += 1
            continue
        value = gap is not None and gap >= RAW_VALUE
        ids = people.get(names.plain(player), [])
        if game is None or any((game, pid) in held for pid in ids):  # not over, or his line is not in yet
            waiting += value
            unsettled += (event, stat, player) in mixed and mixed[event, stat, player][-1] >= blend.VALUE
            continue
        played = con.execute(
            f"select {stat} from game_logs where source='official' and game_id=? "
            f"and espn_id in ({','.join('?' * len(ids))})", (game, *ids)).fetchone()
        actual = played and played[0]
        prices = {"over": over, "under": under}
        if None in prices.values() or not ids:
            left_out += 1
        else:
            for each, price in prices.items():
                result, units = _settle(each, line, price, actual)
                blind[each].append({"stat": stat, "need": break_even(price), "result": result, "units": units})
        if side is None:
            continue
        price, other = prices[side], prices["under" if side == "over" else "over"]
        need = break_even(price)
        result, units = _settle(side, line, price, actual)
        if result in ("won", "lost") and other is not None:
            book = need / (need + break_even(other))
            misses.append(((chance - (result == "won")) ** 2, (book - (result == "won")) ** 2))
        both = mixed.get((event, stat, player))
        if both:
            its, cost, raw, book, mix, worth = both
            got, made = _settle(its, line, cost, actual)
            if got in ("won", "lost"):
                tests.append([(p - (got == "won")) ** 2 for p in (mix, raw, book)])
            if worth >= blend.VALUE:
                blends.append({"night": night, "name": player, "stat": stat, "side": its, "line": line, "price": cost, "gap": worth,
                               "chance": mix, "need": break_even(cost), "actual": actual, "result": got, "units": made})
            if value:
                beside.append({"stat": stat, "side": side, "need": need, "chance": chance, "result": result, "units": units})
        if value:
            bets.append({"night": night, "name": player, "stat": stat, "side": side, "line": line,
                         "price": price, "gap": gap, "chance": chance, "need": need, "actual": actual,
                         "recorded": recorded, "result": result, "units": units})
            later = [copy for at, *copy in copies[event, stat, player] if at > seen]
            no_later += not later
            agreed = moved_to(side, (line, over, under), later)
            if agreed:
                result, units = _settle(side, *agreed, actual)
                market.append({"stat": stat, "side": side, "need": break_even(agreed[1]),
                               "result": result, "units": units})
    decided = [b for b in bets if b["result"] in ("won", "lost")]
    nights = []
    for night in sorted({b["night"] for b in bets}, reverse=True):
        here = [b for b in bets if b["night"] == night]
        nights.append({"night": night, **_tally([b for b in decided if b["night"] == night]), "picks": [
            {k: b[k] for k in ("name", "stat", "side", "line", "price", "gap", "actual", "recorded", "result")}
            for b in sorted(here, key=lambda b: -b["gap"])]})
    return {"total": _tally(decided), "waiting": waiting, "returned": len(bets) - len(decided),
            "bettors": [_bettor("every over", blind["over"]), _bettor("every under", blind["under"]),
                        _bettor("model's picks", bets),
                        *(_bettor(f"model's {side}s", [b for b in bets if b["side"] == side])
                          for side in ("over", "under"))],
            "market": {**_bettor("model + market", market), "side": _split(market, "side", ("over", "under")),
                       "picks": len(bets), "no_later": no_later},
            "blend": _blended(mixed, blends, beside, tests, unsettled, con),
            "left_out": left_out,
            "excluded": [{"night": night, "game": game, "why": why, "n": n}
                         for (night, game, why), n in sorted(excluded.items())],
            "groups": {"stat": _group(decided, lambda b: b["stat"], STATS),
                       "side": _group(decided, lambda b: b["side"], ("over", "under")),
                       "size": _group(decided, _size, [s[2] for s in SIZES])},
            "lines": {"n": len(misses),
                      "model_miss": round(sum(m for m, _ in misses) / len(misses), 4) if misses else None,
                      "book_miss": round(sum(b for _, b in misses) / len(misses), 4) if misses else None},
            "nights": nights}
