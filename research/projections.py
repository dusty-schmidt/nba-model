"""Walk-forward test of the projection card as it ships: it calls the service's own code.

For each month from 2025-26 on, the model is fitted on earlier months only, then asked for
P(over) on every game of that month by a player averaging 15+ minutes. Each game is scored at
three lines: the half point by the player's last-20 average, and one step either side. Those lines
do not depend on the model, so two versions of it can be compared; run this before and after a
change (README.md keeps the scores). "knowing who is out" is the best case: it uses who really sat
out, where the live card has only the injury list. The store's sportsbook lines are too few to score yet.
"""
import collections
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from app import store
from app.projections import absences, service
from app.projections.opponent import games, walk

FIRST = "2025-10"
MIN_AVG_MINUTES = 15
STEP = {"pts": 3, "reb": 1, "ast": 1, "fg3m": 1}


def predictions(con):
    """{stat or "stat, knowing who is out": [(date, projection, actual, [(line, P(over))], player)]}"""
    per = {p: g for p, g in service._load(con).items() if len(g) > service.MIN_PRIOR}
    effects = {}
    for stat, ks in service.OPPONENT_K.items():
        effects[stat] = {}
        walk(games(con, stat), *ks, effects[stat])
    # A row only looks back, so rows built once from the whole history are still blind.
    X = {(p, s): service.features(g, s) for p, g in per.items() for s in service.STATS}
    missing = absences.Absences(con)
    gone = {(p, s): missing.rows(p, s, service.MIN_PRIOR) for p in per for s in absences.STATS}
    mins = service.FEATURES.index("mins20")
    months = sorted({g["date"][:7] for gs in per.values() for g in gs if g["date"][:7] >= FIRST})

    def one(month):
        cache = service.fit({p: [g for g in gs if g["date"] < month] for p, gs in per.items()}, missing)
        found = []
        for stat in service.STATS:
            asked, rows, out = [], [], []
            for pid, gs in per.items():
                for n, (g, row) in enumerate(zip(gs[service.MIN_PRIOR:], X[pid, stat])):
                    if g["date"][:7] == month and row[mins] >= MIN_AVG_MINUTES:
                        asked.append((pid, g))
                        rows.append(row)
                        if stat in absences.STATS:
                            out.append(gone[pid, stat][n])
            versions = {stat: service.expect(cache, stat, np.array(rows))}
            if out:
                versions[stat + ", knowing who is out"] = service.expect(
                    cache, stat, np.array(rows), np.array(out))
            for name, means in versions.items():
                for (pid, g), row, mean in zip(asked, rows, means):
                    day = g["date"][:10]
                    mean = max(mean + effects.get(stat, {}).get((pid, day), 0.0), service.LEAST)
                    sd = service.spread(cache["spread"].get(stat), mean)
                    near = np.floor(row[0]) + 0.5
                    lines = [near + k * STEP[stat] for k in (-1, 0, 1) if near + k * STEP[stat] > 0]
                    found.append((name, (day, mean, g[stat],
                                         [(x, service.p_over(mean, sd, x)) for x in lines], pid)))
        return found

    out = collections.defaultdict(list)
    with ThreadPoolExecutor(4) as pool:
        for found in pool.map(one, months):
            for stat, row in found:
                out[stat].append(row)
    return out


def report(stat, rows):
    print(f"\n{stat}")
    for label, low, high in (("2025-26", "2025-10", "2026-10"), ("2026-27", "2026-10", "2027-10")):
        part = [r for r in rows if low <= r[0] < high]
        if part:
            brier = np.mean([np.mean([(p - (r[2] > x)) ** 2 for x, p in r[3]]) for r in part])
            print(f"  {label} n={len(part)} mae={np.mean([abs(r[2] - r[1]) for r in part]):.4f} "
                  f"brier={brier:.5f}")
    bands = collections.defaultdict(list)
    for r in rows:
        for x, p in r[3]:
            bands[min(int(p * 10), 9)].append((p, r[2] > x))
    print("  said -> happened (chances): " + "  ".join(
        f"{np.mean([p for p, _ in b]):.0%}->{np.mean([w for _, w in b]):.0%} ({len(b)})"
        for _, b in sorted(bands.items())))


if __name__ == "__main__":
    for name, rows in predictions(store.connect()).items():
        report(name, rows)
    sys.stdout.flush()
