"""The scorecard: every pick the model made on a line, scored once its game is over.

prop_picks holds what the model said when a line was first saved, so nothing here is worked out with
hindsight. Results are read from the store each time: a stat corrected later corrects the score.
A pick is a bet only if its value was VALUE or more. Every line, bet or not, tests whose odds were
closer: the average squared miss (Brier score) of the model's chance and of DraftKings' without its cut.

Beside the model are two made-up bettors, one taking every over and one every under, on the same saved
lines. A pick made after its game began, or marked `excluded` in the store, counts nowhere, and its line is
taken from them too. A line only one of them could take, or whose player the store doesn't know, is left out for both.
"""
import collections

from app import names, store
from app.bets import feed
from app.bets.service import STATS, VALUE, break_even

SIZES = ((0.03, 0.05, "3 to 5"), (0.05, 0.10, "5 to 10"), (0.10, 9, "10 and up"))


def _lines(con):
    """One saved line per player, stat and game, on every game the model has judged: the one its pick
    was made on, or the first saved where it made none. (tip, home, away, stat, player, line, over
    price, under price, side, chance, gap, recorded, why it is left out); the last five are None without a pick."""
    found = {}
    for event, *line in con.execute(
            "select l.event_id, l.commence, l.home, l.away, l.stat, l.player, l.line, l.over_price, "
            "l.under_price, k.side, k.chance, k.gap, k.recorded, coalesce(k.excluded, case when "
            "k.recorded >= coalesce(s.start, l.commence) then case when s.seen >= s.start "
            "then 'made after the game began' else 'made after the scheduled start' end end) "
            "from prop_lines l left join prop_picks k "
            "on k.event_id=l.event_id and k.stat=l.stat and k.player=l.player "
            "left join prop_starts s on s.event_id=l.event_id "
            "where l.event_id in (select event_id from prop_picks) "
            "and (k.seen is null or (l.fetched_at=k.seen and l.line=k.line)) "
            "order by l.fetched_at, l.rowid"):
        found.setdefault((event, line[3], line[4]), line)
    return found.values()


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


def _bettor(label, bets):
    by_stat = [_record(stat, [b for b in bets if b["stat"] == stat]) for stat in STATS]
    return {**_record(label, bets), "stat": [g for g in by_stat if g["bets"]]}


def _group(bets, key, labels):
    found = [{"label": label, **_tally([b for b in bets if key(b) == label])} for label in labels]
    return [g for g in found if g["n"]]


def _size(bet):
    return next(label for low, high, label in SIZES if low <= bet["gap"] < high)


def card():
    con = store.connect()
    abbrev, people, games = names.teams(con), names.players(con), _games(con)
    bets, blind, waiting, left_out, misses = [], {"over": [], "under": []}, 0, 0, []
    excluded, held = collections.Counter(), set(con.execute("select game_id, espn_id from held_players"))
    for tip, home, away, stat, player, line, over, under, side, chance, gap, recorded, why in _lines(con):
        night = feed.game_date(tip)
        game = games.get((night, abbrev.get(home.split()[-1]), abbrev.get(away.split()[-1])))
        if why:
            excluded[night, f"{away.split()[-1]} at {home.split()[-1]}", why] += 1
            continue
        value = gap is not None and gap >= VALUE
        ids = people.get(names.plain(player), [])
        if game is None or any((game, pid) in held for pid in ids):  # not over, or his line is not in yet
            waiting += value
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
        if value:
            bets.append({"night": night, "name": player, "stat": stat, "side": side, "line": line,
                         "price": price, "gap": gap, "chance": chance, "need": need, "actual": actual,
                         "recorded": recorded, "result": result, "units": units})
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
