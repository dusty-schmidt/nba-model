"""Does knowing the opponent improve a player's next-game prediction, and does splitting the
opponent's record by the player's archetype improve it further?

Walk-forward by date: every game on a date is predicted from earlier dates only, then added.
  base   the player's mean over their previous 20 games
  opp    base + what this opponent has allowed over expectation this season
  arch   base + the same for this opponent against this archetype, shrunk toward `opp`
League-wide drift is taken out first, so it is not credited to a defense.

The archetypes were fitted on full 2024-25 numbers, so 2024-25 only picks the shrinkage
constants; the scores are from 2025-26 on.

Pass rule, set before the 2026-12-23 run: matchups are a candidate for the odds only if `arch`
has a lower error than both others and the 95% interval (resampling dates) excludes zero.
"""
import collections

import numpy as np

from app import store

WINDOW = 20
MIN_PRIOR = 5
STATS = ("pts", "reb", "ast", "fg3m")
GRID = (50, 100, 200, 400, 800)
TUNE_SEASON = 2025


def walk(rows, k_opp, k_arch):
    """rows: (player, archetype or None, opponent, season, date, value). Returns
    (season, date, base, opp, arch, actual) for each archetyped game with enough history."""
    by_date = collections.defaultdict(list)
    for row in rows:
        by_date[row[4]].append(row)
    history = collections.defaultdict(list)
    total = collections.defaultdict(lambda: [0.0, 0])  # key -> [sum of residuals, games]

    def effect(key, league_key, k, toward):
        (s, n), (ls, ln) = total[key], total[league_key]
        drift = ls / ln if ln else 0.0
        return (s - n * drift + k * toward) / (n + k)

    out = []
    for date in sorted(by_date):
        seen = []
        for pid, arch, opp, season, _, value in by_date[date]:
            past = history[pid]
            if len(past) >= MIN_PRIOR:
                base = float(np.mean(past[-WINDOW:]))
                o = effect((season, opp), season, k_opp, 0.0)
                if arch is not None:
                    a = effect((season, opp, arch), (season, "arch", arch), k_arch, o)
                    out.append((season, date, base, base + o, base + a, float(value)))
                seen.append((season, opp, arch, value - base))
            past.append(float(value))
        for season, opp, arch, resid in seen:  # only now does this date count
            keys = [season, (season, opp)]
            if arch is not None:
                keys += [(season, "arch", arch), (season, opp, arch)]
            for key in keys:
                total[key][0] += resid
                total[key][1] += 1
    return out


def interval(dates, gain, draws=2000):
    """95% interval of the mean per-game gain, resampling whole dates."""
    per = collections.defaultdict(lambda: [0.0, 0])
    for d, g in zip(dates, gain):
        per[d][0] += g
        per[d][1] += 1
    sums = np.array([v[0] for v in per.values()])
    counts = np.array([v[1] for v in per.values()])
    pick = np.random.default_rng(42).integers(0, len(sums), (draws, len(sums)))
    return np.percentile(sums[pick].sum(1) / counts[pick].sum(1), [2.5, 97.5])


def load(con, stat):
    return con.execute(f"""
        select l.espn_id, a.arch, l.opponent, l.season, substr(l.game_date, 1, 10), l.{stat}
        from game_logs l left join player_archetypes a on a.espn_id = l.espn_id
        where l.source='official' and l.minutes > 0 and l.{stat} is not null
        order by 5, l.game_id, l.espn_id""").fetchall()


def score(rows):
    """Pick the constants on the tuning season, then score the later ones."""
    tuning = [r for r in rows if r[3] == TUNE_SEASON]

    def error(k_opp, k_arch, column):
        preds = walk(tuning, k_opp, k_arch)
        return np.mean([abs(p[column] - p[5]) for p in preds])

    k_opp = min(GRID, key=lambda k: error(k, GRID[0], 3))
    k_arch = min(GRID, key=lambda k: error(k_opp, k, 4))
    preds = [p for p in walk(rows, k_opp, k_arch) if p[0] > TUNE_SEASON]
    dates = [p[1] for p in preds]
    err = {name: np.array([abs(p[i] - p[5]) for p in preds])
           for name, i in (("base", 2), ("opp", 3), ("arch", 4))}
    vs_base = interval(dates, err["base"] - err["arch"])
    vs_opp = interval(dates, err["opp"] - err["arch"])
    return {"n": len(preds), "k": (k_opp, k_arch), "vs_base": vs_base, "vs_opp": vs_opp,
            **{name: float(e.mean()) for name, e in err.items()},
            "passes": bool(vs_base[0] > 0 and vs_opp[0] > 0)}


if __name__ == "__main__":
    con = store.connect()
    print("mean absolute error, lower is better; intervals are arch's gain over each")
    for stat in STATS:
        r = score(load(con, stat))
        print(f"{stat:5} n={r['n']} base={r['base']:.4f} opp={r['opp']:.4f} "
              f"arch={r['arch']:.4f} k={r['k']} "
              f"vs base [{r['vs_base'][0]:+.4f}, {r['vs_base'][1]:+.4f}] "
              f"vs opp [{r['vs_opp'][0]:+.4f}, {r['vs_opp'][1]:+.4f}] "
              f"{'PASS' if r['passes'] else 'fail'}")
