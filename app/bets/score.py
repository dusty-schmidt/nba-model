"""The scorecard: every pick the model made on a line, scored once its game is over.

prop_picks holds what the model said when a line was first saved, so nothing here is worked out with
hindsight. Results are read from the store each time: a stat corrected later corrects the score.
A pick is a bet only if its value was VALUE or more. Every line, bet or not, tests whose odds were
closer: the average squared miss (Brier score) of the model's chance and of DraftKings' without its cut.
"""
from app import names, store
from app.bets import feed
from app.bets.service import STATS, VALUE, break_even

SIZES = ((0.03, 0.05, "3 to 5"), (0.05, 0.10, "5 to 10"), (0.10, 9, "10 and up"))


def _picks(con):
    """Each saved pick with its game: (event, tip, home, away, stat, player, side, line, price,
    other side's price, chance, gap)."""
    return con.execute(
        "select k.event_id, l.commence, l.home, l.away, k.stat, k.player, k.side, k.line, k.price, "
        "case k.side when 'over' then l.under_price else l.over_price end, k.chance, k.gap "
        "from prop_picks k join prop_lines l on l.event_id=k.event_id and l.stat=k.stat "
        "and l.player=k.player and l.line=k.line and l.fetched_at=k.seen "
        "group by k.event_id, k.stat, k.player").fetchall()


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


def _group(bets, key, labels):
    found = [{"label": label, **_tally([b for b in bets if key(b) == label])} for label in labels]
    return [g for g in found if g["n"]]


def _size(bet):
    return next(label for low, high, label in SIZES if low <= bet["gap"] < high)


def card():
    con = store.connect()
    abbrev, people, games = names.teams(con), names.players(con), _games(con)
    bets, waiting, misses = [], 0, []
    for _, tip, home, away, stat, player, side, line, price, other, chance, gap in _picks(con):
        night = feed.game_date(tip)
        game = games.get((night, abbrev.get(home.split()[-1]), abbrev.get(away.split()[-1])))
        if game is None:
            waiting += gap >= VALUE
            continue
        ids = people.get(names.plain(player), [])
        played = con.execute(
            f"select {stat} from game_logs where source='official' and game_id=? "
            f"and espn_id in ({','.join('?' * len(ids))})", (game, *ids)).fetchone()
        actual = played and played[0]
        result = "sat out" if actual is None else "push" if actual == line else \
            "won" if (actual > line) == (side == "over") else "lost"
        need = break_even(price)
        if result in ("won", "lost") and other is not None:
            book = need / (need + break_even(other))
            misses.append(((chance - (result == "won")) ** 2, (book - (result == "won")) ** 2))
        if gap >= VALUE:
            units = 1 / need - 1 if result == "won" else -1 if result == "lost" else 0
            bets.append({"night": night, "name": player, "stat": stat, "side": side, "line": line,
                         "price": price, "gap": gap, "chance": chance, "need": need, "actual": actual,
                         "result": result, "units": units})
    decided = [b for b in bets if b["result"] in ("won", "lost")]
    nights = []
    for night in sorted({b["night"] for b in bets}, reverse=True):
        here = [b for b in bets if b["night"] == night]
        nights.append({"night": night, **_tally([b for b in decided if b["night"] == night]), "picks": [
            {k: b[k] for k in ("name", "stat", "side", "line", "price", "gap", "actual", "result")}
            for b in sorted(here, key=lambda b: -b["gap"])]})
    return {"total": _tally(decided), "waiting": waiting, "returned": len(bets) - len(decided),
            "groups": {"stat": _group(decided, lambda b: b["stat"], STATS),
                       "side": _group(decided, lambda b: b["side"], ("over", "under")),
                       "size": _group(decided, _size, [s[2] for s in SIZES])},
            "lines": {"n": len(misses),
                      "model_miss": round(sum(m for m, _ in misses) / len(misses), 4) if misses else None,
                      "book_miss": round(sum(b for _, b in misses) / len(misses), 4) if misses else None},
            "nights": nights}
