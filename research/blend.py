"""Does the model's chance get better mixed with DraftKings'? The method and rule are research/blend.md's, set beforehand.

It reads a copy of the store (`python -m app.store <folder>`), never the live one, and no list or line from outside:
    DATA_DIR=<folder> uv run python -m research.blend
December 23 has no recorded chances, so a second copy, cut off before that night, is worked out in <folder>/d23.
"""
import collections
import sys

import numpy as np

from app import names, store
from app.bets import blend, feed, score
from app.bets.service import VALUE, break_even

FIRST = "2026-12-23"
WEIGHTS = (0.0, 0.10, 0.25, 0.50, 1.0)
rng = np.random.default_rng(20261228)


def replay(folder):
    """{(event, stat, player): the model's chance of the over} for December 23, from the games before it."""
    import sqlite3
    from unittest import mock

    from app.bets import service
    con = sqlite3.connect(f"{folder}/nba.db")
    for table in ("game_logs", "team_games"):
        con.execute(f"delete from {table} where game_date >= ?", (FIRST,))
    con.commit()
    con.row_factory = None
    with mock.patch.object(service.injuries, "current", lambda con: None), \
            mock.patch("app.matchups.service.today", lambda: FIRST):  # no list had been saved yet
        people, abbrev, found = names.players(con), names.teams(con), {}
        for stat in service.STATS:
            lines = [r for r in con.execute(
                "select event_id, player, line, home, away, commence from prop_lines where stat=? order by fetched_at", (stat,))
                if feed.game_date(r[5]) == FIRST]
            pids = sorted({p for r in lines for p in people.get(names.plain(r[1]), ())})
            rated = service.projections.project_many(con, pids, (stat,), FIRST)
            for event, player, line, home, away, _ in lines:
                teams = {abbrev.get(home.split()[-1]), abbrev.get(away.split()[-1])}
                res = next((rated[p] for p in people.get(names.plain(player), []) if p in rated and rated[p]["next"]
                            and {rated[p]["team"], rated[p]["next"]["opp"]} == teams), None)
                chances = res and service._chances(res, stat, line)
                if chances:
                    found.setdefault((event, stat, player, line), chances["over"])
    if not found:
        sys.exit(f"nothing was rated for {FIRST}")
    return found


def graded(con, d23):
    """One row per decided line: game, night, stat, the over's chance by the model and by DraftKings, both needs, whether it won."""
    abbrev, people, games, rows, out = names.teams(con), names.players(con), score._games(con), [], collections.Counter()
    first = {}
    for r in con.execute("select event_id, fetched_at, commence, home, away, stat, player, line, over_price, under_price "
                         "from prop_lines order by fetched_at, rowid"):
        if feed.game_date(r[2]) == FIRST:
            first.setdefault((r[0], r[5], r[6]), (*r, None, None, None, None, None))
    for event, seen, tip, home, away, stat, player, line, over, under, side, chance, gap, recorded, why in \
            [*first.values(), *score._lines(con)]:
        night = feed.game_date(tip)
        raw = d23.get((event, stat, player, line)) if night == FIRST else \
            None if side is None else chance if side == "over" else 1 - chance
        game = games.get((night, abbrev.get(home.split()[-1]), abbrev.get(away.split()[-1])))
        ids = people.get(names.plain(player), [])
        got = game and ids and con.execute(
            f"select {stat} from game_logs where source='official' and game_id=? and espn_id in ({','.join('?' * len(ids))})",
            (game, *ids)).fetchone()
        reason = "excluded" if why else "no chance from the model" if raw is None else "one price" if None in (over, under) else \
            "not finished" if not game else "sat out" if not got else "push" if got[0] == line else None
        if reason:
            out[night, reason] += 1
            continue
        need = {"over": break_even(over), "under": break_even(under)}
        rows.append({"game": game, "night": night, "stat": stat, "player": player, "line": line, "raw": raw, "gap": gap, "side": side,
                     "book": blend.fair(need["over"], need["under"]), "need": need, "over": got[0] > line})
    return rows, out


def losses(p, won):
    p = np.clip(p, blend.EDGE, 1 - blend.EDGE)
    return (p - won) ** 2, -np.where(won, np.log(p), np.log(1 - p))


def redraw(rows, *columns, times=10_000):
    """Sums of each column over whole games redrawn."""
    games = {g: k for k, g in enumerate(dict.fromkeys(r["game"] for r in rows))}
    sums = np.zeros((len(games), len(columns)))
    for r, *values in zip(rows, *columns):
        sums[games[r["game"]]] += values
    return sums[rng.integers(0, len(games), (times, len(games)))].sum(1), len(games)


def span(x):
    lo, hi = np.percentile(x, [2.5, 97.5])
    return f"[{lo:+.4f}, {hi:+.4f}]"


def picks(rows, weight, least):
    """The bets on the side with the most value, where that is `least` or more: (row, side, chance, value, won, units)."""
    found = []
    for r in rows:
        over = r["raw"] if weight == 1 else blend.mix(r["raw"], r["book"], weight)
        chance = {"over": over, "under": 1 - over}
        side = max(chance, key=lambda s: chance[s] - r["need"][s])
        value = round(chance[side] - r["need"][side], 3)
        if weight == 1 and r["gap"] is not None:  # as recorded, before its chance was rounded
            side, value = r["side"], r["gap"]
        if value >= least:
            won = r["over"] == (side == "over")
            found.append((r, side, chance[side], value, won, 1 / r["need"][side] - 1 if won else -1))
    return found


def table(label, bets, nights):
    if not bets:
        print(f"  {label:24} none")
        return
    n, won = len(bets), sum(b[4] for b in bets)
    said, need = np.mean([b[2] for b in bets]), np.mean([b[0]["need"][b[1]] for b in bets])
    (s, games) = redraw([b[0] for b in bets], [b[4] - b[2] for b in bets], [1] * n, [b[5] for b in bets])
    by = collections.Counter(b[0]["stat"] for b in bets)
    print(f"  {label:24} {n:4} ({n / nights:.0f} a night) {won}-{n - won}  won {won / n:.1%} said {said:.1%} needed {need:.1%} "
          f"{sum(b[5] for b in bets):+.2f}u [{np.percentile(s[:, 2], 2.5):+.0f}, {np.percentile(s[:, 2], 97.5):+.0f}]; won minus said "
          f"{won / n - said:+.1%} {span(s[:, 0] / np.maximum(s[:, 1], 1))}; unders {sum(b[1] == 'under' for b in bets)}; {dict(by)}")


def report(title, rows):
    nights = len({r["night"] for r in rows})
    won = np.array([r["over"] for r in rows])
    raw, book = (np.array([r[k] for r in rows]) for k in ("raw", "book"))
    print(f"\n== {title}: {len(rows)} lines, {len({r['game'] for r in rows})} games, {nights} nights")
    base, dk = losses(raw, won), losses(book, won)
    for w in WEIGHTS:
        p = np.array([blend.mix(a, b, w) for a, b in zip(raw, book)]) if 0 < w < 1 else raw if w else book
        mine, text = losses(p, won), []
        for k, name in enumerate(("Brier", "log loss")):
            s, _ = redraw(rows, mine[k] - base[k], mine[k] - dk[k], [1] * len(rows))
            text.append(f"{name} {mine[k].mean():.4f}; minus model {(mine[k] - base[k]).mean():+.4f} {span(s[:, 0] / s[:, 2])}; "
                        f"minus DraftKings {(mine[k] - dk[k]).mean():+.4f} {span(s[:, 1] / s[:, 2])}")
        print(f"  weight {w:.2f}: " + "\n               ".join(text))


def main():
    from app.config import settings
    con = store.connect()
    rows, out = graded(con, replay(f"{settings.data_dir}/d23"))
    print("lines used", collections.Counter(r["night"] for r in rows)); print("left out", dict(out))
    recorded = [r for r in rows if r["night"] != FIRST]
    for title, some in (("all", rows), ("recorded chances only", recorded)):
        report(title, some)
        nights, old = len({r["night"] for r in some}), picks(some, 1, VALUE)
        table("model, value 3+", old, nights)
        same = [(r, side, blend.mix(chance, r["book"] if side == "over" else 1 - r["book"]), v, won, u) for r, side, chance, v, won, u in old]
        table("same bets, blend's word", same, nights)
        for w in WEIGHTS[1:]:
            for least in (0, 0.01, 0.02, 0.03):
                table(f"weight {w:.2f}, value {least * 100:.0f}+", picks(some, w, least), nights)
        table("DraftKings alone, 0+", picks(some, 0, 0), nights)
    for stat in feed.MARKETS:
        report(stat, [r for r in rows if r["stat"] == stat])


if __name__ == "__main__":
    sys.exit(main())
