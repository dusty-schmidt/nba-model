"""Does the expected pace of a game improve the projections as they ship?

Possessions = FGA + 0.44 FTA - OREB + TOV, averaged over both teams, per 48 minutes (overtime taken
out). A team's pace is how far its games ran from the league's after allowing for each opponent, pulled
toward zero early in the season. Expected pace = league + both teams, from earlier dates only.
What matters to a player is that against the pace of the 20 games his averages come from ("rel").

  scale     projection x (1 + b x (rel - 1)); b per stat, fitted on earlier months' own misses
  features  rel and the matchup's distance from the league's pace, given to the boosters
  ceiling   `scale` with the pace the game really had: nobody can know it beforehand

Walk-forward by month, on research/projections.py's games and lines. The pull (K) is picked on 2024-25.

Pass rule, set before the first run (2026-12-24): pace ships for a stat only if its Brier score is
better in 2025-26 AND in 2026-27, each with a 95% interval (resampling dates) that excludes zero, and
its mean absolute error is no worse in either. Judged on the version that knows who is out, where the
stat ships with it.

Usage: DATA_DIR=<a copy> python -m research.pace <file to keep the predictions in>
"""
import collections
import multiprocessing
import pickle
import sys

import numpy as np

from app import store
from app.projections import absences, service
from app.projections.opponent import games, walk
from research.opptest import interval
from research.projections import MIN_AVG_MINUTES, STEP

K_GRID = (2, 4, 6, 8, 12, 16, 24, 40)
WARM_UP = "2024-12"  # months from here give the misses the first b is fitted on
SEASONS = (("2025-26", "2025-10", "2026-10"), ("2026-27", "2026-10", "2027-10"))


def played(con):
    """[(date, season, game, team, other team, pace)] in date order."""
    length = {}
    for game, mins in con.execute(
            "select game_id, max(m) from (select game_id, opponent, sum(minutes) m from game_logs "
            "where source='official' group by 1, 2) group by 1"):
        length[game] = 48 + 5 * max(0, round((mins / 5 - 48) / 5))
    out = []
    for day, season, game, home, away, poss in con.execute(
            "select h.game_date, h.season, h.game_id, ht.abbrev, at.abbrev, "
            "(h.fga + .44*h.fta - h.oreb + h.tov + a.fga + .44*a.fta - a.oreb + a.tov) / 2 "
            "from team_games h join team_games a on a.game_id=h.game_id and a.team_id > h.team_id "
            "join teams ht on ht.team_id=h.team_id join teams at on at.team_id=a.team_id "
            "order by 1, 3"):
        out.append((day[:10], season, game, home, away, poss * 48 / length[game]))
    return out


def expected(rows, k, ask=()):
    """{game: (expected pace, league pace, home team's, away team's)} from earlier dates only. `ask`
    holds games not yet played, as rows with no pace."""
    by_date = collections.defaultdict(list)
    for r in [*rows, *ask]:
        by_date[r[0]].append(r)
    team = collections.defaultdict(lambda: [0.0, 0])
    league, prior, season, out = [0.0, 0], None, None, {}
    for day in sorted(by_date):
        if by_date[day][0][1] != season:
            if league[1]:
                prior = league[0] / league[1]
            season, league, team = by_date[day][0][1], [0.0, 0], collections.defaultdict(lambda: [0.0, 0])
        known = prior is not None or league[1]
        level = ((league[0] + 50 * prior) / (league[1] + 50) if prior else league[0] / league[1]) if known else None
        rate = lambda t: team[t][0] / (team[t][1] + k)  # noqa: E731
        seen = []
        for _, _, game, home, away, pace in by_date[day]:
            if level is not None:
                h, a = rate(home), rate(away)
                out[game] = (level + h + a, level, h, a)
                if pace is not None:
                    seen += [(home, pace - level - a), (away, pace - level - h)]
            if pace is not None:
                league[0] += pace
                league[1] += 1
        for t, extra in seen:
            team[t][0] += extra
            team[t][1] += 1
    return out


def pull(rows):
    """The K that predicts 2024-25 best."""
    first = [r for r in rows if r[1] == 2025]

    def miss(k):
        e = expected(first, k)
        return np.mean([(e[r[2]][0] - r[5]) ** 2 for r in first if r[2] in e])
    return min(K_GRID, key=miss)


def with_pace(games_, stat, upcoming=None, plain=service.features):
    extra = np.array([(g["rel"], g["away_from_league"]) for g in games_[service.MIN_PRIOR:]]).reshape(-1, 2)
    return np.hstack([plain(games_, stat, upcoming), extra])


def _month(month):
    """Every version's projection for each scored game of the month."""
    before = {p: [g for g in gs if g["date"] < month] for p, gs in PER.items()}
    fits = {"shipped": service.fit(before, MISSING)}
    plain, service.features = service.features, with_pace
    fits["features"] = service.fit(before, MISSING)
    service.features = plain
    found = []
    for stat in service.STATS:
        asked, rows, out = [], [], []
        for pid, gs in PER.items():
            for n, g in enumerate(gs[service.MIN_PRIOR:]):
                row = X[pid, stat][n]
                if g["date"][:7] == month and row[service.FEATURES.index("mins20")] >= MIN_AVG_MINUTES:
                    asked.append((pid, g))
                    rows.append(row)
                    if stat in absences.STATS:
                        out.append(GONE[pid, stat][n])
        rows, out = np.array(rows), np.array(out) if out else None
        wide = np.hstack([rows, [(g["rel"], g["away_from_league"]) for _, g in asked]])
        means = {v: service.expect(fits[v], stat, x, out)
                 for v, x in (("shipped", rows), ("features", wide))}
        for i, (pid, g) in enumerate(asked):
            day = g["date"][:10]
            shift = EFFECTS.get(stat, {}).get((pid, day), 0.0)
            near = np.floor(rows[i][0]) + 0.5
            found.append({"stat": stat, "day": day, "month": month, "pid": pid, "actual": g[stat],
                          "shipped": max(means["shipped"][i] + shift, service.LEAST),
                          "features": max(means["features"][i] + shift, service.LEAST), "shift": shift,
                          "lines": [near + j * STEP[stat] for j in (-1, 0, 1) if near + j * STEP[stat] > 0],
                          **{key: g[key] for key in ("rel", "rel_real", "away_from_league", "mins")}})
    return found, {(month, v, s): c["spread"].get(s) for v, c in fits.items() for s in service.STATS}


def prepare(con):
    """Everything the months share, kept in globals for the worker processes."""
    global PER, X, GONE, MISSING, EFFECTS
    rows = played(con)
    k = pull(rows)
    exp = expected(rows, k)
    real, teams = {r[2]: r[5] for r in rows}, {}
    for pid, day, game in con.execute("select espn_id, game_date, game_id from game_logs "
                                      "where source='official' and minutes > 0"):
        teams[pid, day] = game
    PER = {p: g for p, g in service._load(con).items() if len(g) > service.MIN_PRIOR}
    for pid, gs in PER.items():
        ids = [teams[pid, g["date"]] for g in gs]
        for i, (g, game) in enumerate(zip(gs, ids)):
            usual = np.mean([real[x] for x in ids[max(0, i - service.WINDOW):i]]) if i else real[game]
            e, level = exp.get(game, (usual, usual))[:2]
            g["rel"], g["rel_real"], g["away_from_league"] = e / usual, real[game] / usual, e - level
    EFFECTS = {}
    for stat, ks in service.OPPONENT_K.items():
        EFFECTS[stat] = {}
        walk(games(con, stat), *ks, EFFECTS[stat])
    X = {(p, s): service.features(g, s) for p, g in PER.items() for s in service.STATS}
    MISSING = absences.Absences(con)
    GONE = {(p, s): MISSING.rows(p, s, service.MIN_PRIOR) for p in PER for s in absences.STATS}
    return rows, exp, k


def slope(rows, key):
    """b: how much of a change in pace reaches the stat, from the misses of earlier months."""
    x = np.array([r["shipped"] * (r[key] - 1) for r in rows])
    y = np.array([r["actual"] - r["shipped"] for r in rows])
    return float(x @ y / (x @ x))


def add_scaled(rows):
    """Adds "scale" and "ceiling" to each row, and returns the b used by (stat, month, version)."""
    used = {}
    for stat in service.STATS:
        mine = [r for r in rows if r["stat"] == stat]
        for month in sorted({r["month"] for r in mine}):
            earlier = [r for r in mine if r["month"] < month]
            for version, key in (("scale", "rel"), ("ceiling", "rel_real")):
                b = used[stat, month, version] = slope(earlier, key) if earlier else 0.0
                for r in mine:
                    if r["month"] == month:
                        r[version] = max(r["shipped"] * (1 + b * (r[key] - 1)), service.LEAST)
    return used


def judge(rows, curves):
    """Adds each version's absolute miss and Brier score to its row."""
    for r in rows:
        for v in ("shipped", "features", "scale", "ceiling"):
            sd = service.spread(curves[r["month"], "features" if v == "features" else "shipped", r["stat"]], r[v])
            r["p", v] = [service.p_over(r[v], sd, x) for x in r["lines"]]
            r["brier", v] = np.mean([(p - (r["actual"] > x)) ** 2 for p, x in zip(r["p", v], r["lines"])])
            r["mae", v] = abs(r["actual"] - r[v])


def gains(rows, version, measure):
    gain = np.array([r[measure, "shipped"] - r[measure, version] for r in rows])
    return gain.mean(), interval([r["day"] for r in rows], gain)


def report(rows, title):
    print(f"\n{title}, n={len(rows)}")
    for measure in ("brier", "mae"):
        base = np.mean([r[measure, "shipped"] for r in rows])
        print(f"  {measure:5} shipped {base:.5f} | " + " | ".join(
            "{} {:+.5f} [{:+.5f}, {:+.5f}]".format(v, g, *ci) for v in ("scale", "features", "ceiling")
            for g, ci in [gains(rows, v, measure)]))


def calibration(rows, version):
    """How far said was from happened, averaged over ten bands of chance."""
    p = np.array([x for r in rows for x in r["p", version]])
    won = np.array([r["actual"] > x for r in rows for x in r["lines"]])
    band = np.minimum((p * 10).astype(int), 9)
    return sum(abs(p[band == b].mean() - won[band == b].mean()) * (band == b).mean() for b in set(band))


def main(path):
    con = store.connect()
    rows, exp, k = prepare(con)
    print(f"K={k}, picked on 2024-25. Expected against real pace:")
    for season in (2025, 2026, 2027):
        for label, part in (("all", [r for r in rows if r[1] == season and r[2] in exp]),):
            e, a = np.array([exp[r[2]][0] for r in part]), np.array([r[5] for r in part])
            level = np.array([exp[r[2]][1] for r in part])
            print(f"  {season - 1}-{season % 100} games={len(part)} mean={a.mean():.1f} sd real={a.std():.2f} "
                  f"sd expected={e.std():.2f} r={np.corrcoef(e, a)[0, 1]:.3f} "
                  f"miss {np.abs(a - e).mean():.2f} (league average alone {np.abs(a - level).mean():.2f})")
    months = sorted({g["date"][:7] for gs in PER.values() for g in gs if g["date"][:7] >= WARM_UP})
    found, curves = [], {}
    with multiprocessing.get_context("fork").Pool(8) as pool:
        for part, curve in pool.imap_unordered(_month, months):
            found += part
            curves.update(curve)
    used = add_scaled(found)
    judge(found, curves)
    with open(path, "wb") as f:
        pickle.dump((found, used, k), f)
    scored = [r for r in found if r["month"] >= SEASONS[0][1]]
    for stat in service.STATS:
        print(f"\n===== {stat}: b by month " + " ".join(
            f"{m[2:]}:{b:+.2f}/{used[stat, m, 'ceiling']:+.2f}" for (s, m, v), b in sorted(used.items())
            if s == stat and v == "scale" and m >= SEASONS[0][1]) + "  (expected / real pace)")
        for label, low, high in SEASONS:
            part = [r for r in scored if r["stat"] == stat and low <= r["day"] < high]
            report(part, label)
            print("  said against happened: " + ", ".join(
                f"{v} {calibration(part, v):.2%}" for v in ("shipped", "scale", "features", "ceiling")))
        part = sorted((r for r in scored if r["stat"] == stat), key=lambda r: r["rel"])
        tenth = len(part) // 10
        for label, some in (("slowest tenth", part[:tenth]), ("fastest tenth", part[-tenth:])):
            report(some, f"{label} (rel {some[0]['rel']:.3f} to {some[-1]['rel']:.3f})")
            print("  actual less projected: " + ", ".join(
                f"{v} {np.mean([r['actual'] - r[v] for r in some]):+.3f}" for v in ("shipped", "scale", "features")))


if __name__ == "__main__":
    main(sys.argv[1])
    sys.stdout.flush()
