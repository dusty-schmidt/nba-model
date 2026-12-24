"""Walk-forward test of the projection card as it ships: it calls the service's own code.

For each month from 2025-26 on, the model is fitted on earlier months only and then asked for
P(over) on every game of that month by a player averaging 20+ minutes. The line is the half
point by the card's venue-averaged projection (the store has no sportsbook lines, so this says
whether the percentages are honest, not whether they beat a book).

Variants, and the rules set before the 2026-12-23 run:
  averaged   venue unknown: home and away averaged (what was live)
  venue      the real venue. Ships unless it is measurably worse than `averaged`
  opponent   venue + the opponent x archetype effect (points and rebounds)
  empirical  venue + the archetype's real misses instead of a normal curve (rebounds, assists)
  both       opponent and empirical together
`opponent` and `empirical` ship for a stat only if their Brier score beats `venue` and the 95%
interval of the gain (resampling dates) excludes zero. Run once; no other variants.

Second run, same day, same rule: `empirical` for points too, because the first run showed points
overs 4 to 6 points high. It ships if `both` beats `opponent` (what points ship with).
"""
import collections
import math

import numpy as np

from app import store
from app.projections import service
from app.projections.opponent import games as opponent_rows, walk
from research.opptest import interval

OPPONENT_K = service.OPPONENT_K
EMPIRICAL = ("pts", "reb", "ast")
FIRST = "2025-10"
MIN_AVG_MINUTES = 20


def predictions(con):
    """{stat: {variant: [(date, p_over, went_over)]}}"""
    per = service._load(con)
    effects = {}
    for stat, (k_opp, k_arch) in OPPONENT_K.items():
        effects[stat] = {}
        walk(opponent_rows(con, stat), k_opp, k_arch, effects[stat])
    months = sorted({g["date"][:7] for games in per.values() for g in games
                     if g["date"][:7] >= FIRST})
    out = {s: collections.defaultdict(list) for s in service.STATS}
    for month in months:
        cache = service.fit({p: [g for g in games if g["date"] < month]
                             for p, games in per.items()})
        items, actual = [], []
        for pid, games in per.items():
            for i, g in enumerate(games):
                if i < service.MIN_PRIOR or g["date"][:7] != month:
                    continue
                if np.mean([h["mins"] for h in games[max(0, i - service.WINDOW):i]]) \
                        < MIN_AVG_MINUTES:
                    continue
                items.append((pid, games[:i], g["arch"], g["home"]))
                actual.append(g)
        for stat in service.STATS:
            averaged = service.estimate(cache, stat, [(p, h, a, None) for p, h, a, _ in items])
            venue = service.estimate(cache, stat, items)
            learned = service.LEARNED[stat]
            for (pid, _, arch, _), g, (mu0, _), (mu, sd) in zip(items, actual, averaged, venue):
                line = math.floor(mu0) + 0.5
                misses = cache["emp"][stat].get(arch)
                usual = None if learned else misses  # what the card does today
                date = g["date"][:10]
                shift = effects.get(stat, {}).get((pid, date), 0.0)
                variants = {"averaged": (mu0, usual), "venue": (mu, usual)}
                if stat in OPPONENT_K:
                    variants["opponent"] = (mu + shift, usual)
                if stat in EMPIRICAL:
                    variants["empirical"] = (mu, misses)
                    if stat in OPPONENT_K:
                        variants["both"] = (mu + shift, misses)
                for name, (mean, emp) in variants.items():
                    out[stat][name].append(
                        (date, service.p_over(mean, sd, line, emp), g[stat] > line))
        print(f"  {month}: {len(items)} games", flush=True)
    return out


def brier(rows):
    return np.array([(p - went) ** 2 for _, p, went in rows])


def log_loss(rows):
    p = np.clip([r[1] for r in rows], 1e-3, 1 - 1e-3)
    went = np.array([r[2] for r in rows], dtype=float)
    return float(-(went * np.log(p) + (1 - went) * np.log(1 - p)).mean())


def calibration(rows):
    """For each 5-point band of P(over): how often it actually went over."""
    bands = collections.defaultdict(list)
    for _, p, went in rows:
        bands[min(max(int(p * 20), 4), 14)].append((p, went))
    return [(np.mean([p for p, _ in b]), np.mean([w for _, w in b]), len(b))
            for _, b in sorted(bands.items())]


if __name__ == "__main__":
    results = predictions(store.connect())
    for stat, variants in results.items():
        print(f"\n{stat}")
        for name, rows in variants.items():
            line = f"  {name:9} n={len(rows)} brier={brier(rows).mean():.5f} " \
                   f"logloss={log_loss(rows):.5f}"
            against = {"venue": "averaged", "both": "opponent"}.get(name, "venue")
            if name != "averaged":
                gain = brier(variants[against]) - brier(rows)
                low, high = interval([r[0] for r in rows], gain)
                line += f" gain over {against} [{low:+.5f}, {high:+.5f}]"
            print(line)
        for name, rows in variants.items():
            print(f"  calibration, {name} (said -> happened, games): " + "  ".join(
                f"{said:.0%}->{happened:.0%} ({n})" for said, happened, n in calibration(rows)))
