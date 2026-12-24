"""Do game lines (spread and total) improve the projections as they ship?

A team's implied total = total / 2 - its spread / 2 (the favourite's spread is minus). It is compared with what
the team has scored: its season average, its last 10, or its points in the 20 games a player's averages come
from. Overtime games are left out of all three. Only earlier games are used. Every version is a projection x
(1 + b x signal), b per stat fitted on the misses of earlier months, unless it says otherwise:

  own       implied total against the team's points in the player's own last 20 games, less 1
  season    ... against the team's season average        last10    ... against its last 10 games
  blowout   how lopsided the spread is, in tens of points, against the average game
  instead   `own`, on the projection without the opponent effect (points and rebounds only)
  boosted   the implied total, `own`, the spread and its size, given to the boosters

  no line   the team's season average against its last 10: how much of `last10` needs no betting line at all.
            Added after the first run as a check, so it cannot pass

Each is run on closing lines and on opening ones. Closing lines know late injury news; opening ones do not.

Pass rule, the same as research/pace.py's and set before the first run (2026-12-24): a version ships for a
stat only if its Brier score is better in 2025-26 AND in 2026-27, each with a 95% interval (resampling
dates) that excludes zero, and its mean absolute error is no worse in either.

Usage: DATA_DIR=<a copy> python -m research.implied fit|score <lines.csv> <file for the predictions>
lines.csv: date, home, away, book, open spread, close spread, open total, close total (home team's spread),
read from ESPN's odds record for each game (its in-game "Live Odds" entries left out).
"""
import collections
import csv
import multiprocessing
import pickle
import sys

import numpy as np
from scipy.stats import nbinom

from app import store
from app.projections import absences, service
from app.projections.opponent import games, walk
from research.opptest import interval
from research.pace import SEASONS, WARM_UP
from research.projections import MIN_AVG_MINUTES, STEP

PLAIN = service.features
WHEN = ("close", "open")
BOOSTED = ("own", "implied", "spread", "size")


def read_lines(path):
    """{(date, team): {"close": (implied total, team's spread), "open": ...}}"""
    out = {}
    with open(path) as f:
        for r in csv.DictReader(f):
            for team, sign in ((r["home"], 1), (r["away"], -1)):
                mine = {}
                for when in WHEN:
                    if r[f"{when}_spread"] and r[f"{when}_total"]:
                        spread, total = sign * float(r[f"{when}_spread"]), float(r[f"{when}_total"])
                        mine[when] = (total / 2 - spread / 2, spread)
                out[r["date"], team] = mine
    return out


def scores(con):
    """{team: [(date, season, points or None if it went to overtime)]} in date order."""
    long = {g for g, m in con.execute(
        "select game_id, max(m) from (select game_id, opponent, sum(minutes) m from game_logs where "
        "source='official' group by 1, 2) group by 1") if m / 5 > 50.5}
    out = collections.defaultdict(list)
    for team, day, season, game, pts in con.execute(
            "select t.abbrev, substr(g.game_date, 1, 10), g.season, g.game_id, g.pts from team_games g "
            "join teams t using(team_id) order by 2"):
        out[team].append((day, season, None if game in long else pts))
    return out


def averages(log):
    """{date: (season average, last-10 average)} before each game; None until there are 5."""
    out, season, past = {}, None, []
    for day, s, pts in log:
        if s != season:
            season, past = s, []
        out[day] = (np.mean(past), np.mean(past[-10:])) if len(past) >= 5 else (None, None)
        if pts is not None:
            past.append(pts)
    return out


def boosted(when):
    def build(games_, stat, upcoming=None):
        extra = np.array([g[when] for g in games_[service.MIN_PRIOR:]], dtype=float).reshape(-1, len(BOOSTED))
        return np.hstack([PLAIN(games_, stat, upcoming), extra])
    return build


def _month(month):
    before = {p: [g for g in gs if g["date"] < month] for p, gs in PER.items()}
    fits = {"shipped": service.fit(before, MISSING)}
    for when in WHEN:
        service.features = boosted(when)
        fits[when] = service.fit(before, MISSING)
    service.features = PLAIN
    found, curves = {}, {(month, v, s): c["spread"].get(s) for v, c in fits.items() for s in service.STATS}
    for stat in service.STATS:
        asked = [(pid, g, X[pid, stat][n], GONE[pid, stat][n] if stat in absences.STATS else None)
                 for pid, gs in PER.items() for n, g in enumerate(gs[service.MIN_PRIOR:])
                 if g["date"][:7] == month and X[pid, stat][n][service.FEATURES.index("mins20")] >= MIN_AVG_MINUTES]
        rows = np.array([a[2] for a in asked])
        out = np.array([a[3] for a in asked]) if stat in absences.STATS else None
        cols = {"shift": np.array([EFFECTS.get(stat, {}).get((p, g["date"][:10]), 0.0) for p, g, *_ in asked]),
                "actual": np.array([g[stat] for _, g, *_ in asked]), "last20": rows[:, 0],
                "day": np.array([g["date"][:10] for _, g, *_ in asked]), "mins": np.array([g["mins"] for _, g, *_ in asked]),
                "team": np.array([g["team"] for _, g, *_ in asked])}
        for key in SIGNALS:
            cols[key] = np.array([g[key] for _, g, *_ in asked], dtype=float)
        cols["shipped"] = service.expect(fits["shipped"], stat, rows, out) + cols["shift"]
        for when in WHEN:
            wide = np.hstack([rows, np.array([g[when] for _, g, *_ in asked], dtype=float)])
            cols["boosted " + when] = service.expect(fits[when], stat, wide, out) + cols["shift"]
        found[stat] = cols
    return month, found, curves


SIGNALS = tuple(f"{s} {w}" for w in WHEN for s in ("own", "season", "last10", "size", "implied"))


def fit(con, lines, path):
    global PER, X, GONE, MISSING, EFFECTS
    team_log = scores(con)
    usual = {t: averages(log) for t, log in team_log.items()}
    points = {(t, d): pts for t, log in team_log.items() for d, _, pts in log}
    MISSING = absences.Absences(con)
    PER = {p: g for p, g in service._load(con).items() if len(g) > service.MIN_PRIOR}
    nan, sizes = float("nan"), {w: np.mean([abs(v[w][1]) for v in lines.values() if w in v]) for w in WHEN}
    for pid, gs in PER.items():
        teams = [MISSING._teams[pid][g["date"][:10]] for g in gs]
        for i, (g, team) in enumerate(zip(gs, teams)):
            day = g["date"][:10]
            past = [points[t, x["date"][:10]] for t, x in zip(teams[max(0, i - service.WINDOW):i], gs[max(0, i - service.WINDOW):i])]
            past = [x for x in past if x is not None]
            season, last10 = usual[team][day]
            g["team"] = team
            for when in WHEN:
                implied, spread = lines.get((day, team), {}).get(when, (nan, nan))
                g[f"own {when}"] = implied / np.mean(past) - 1 if past else nan
                g[f"season {when}"] = implied / season - 1 if season else nan
                g[f"last10 {when}"] = implied / last10 - 1 if last10 else nan
                g[f"size {when}"] = (abs(spread) - sizes[when]) / 10
                g[f"implied {when}"] = implied
                g[when] = (g[f"own {when}"], implied, spread, abs(spread))
    EFFECTS = {}
    for stat, ks in service.OPPONENT_K.items():
        EFFECTS[stat] = {}
        walk(games(con, stat), *ks, EFFECTS[stat])
    X = {(p, s): service.features(g, s) for p, g in PER.items() for s in service.STATS}
    GONE = {(p, s): MISSING.rows(p, s, service.MIN_PRIOR) for p in PER for s in absences.STATS}
    months = sorted({g["date"][:7] for gs in PER.values() for g in gs if g["date"][:7] >= WARM_UP})
    parts, curves = {}, {}
    with multiprocessing.get_context("fork").Pool(8) as pool:
        for month, found, curve in pool.imap_unordered(_month, months):
            parts[month] = found
            curves.update(curve)
    data = {}
    for stat in service.STATS:
        data[stat] = {k: np.concatenate([parts[m][stat][k] for m in months]) for k in parts[months[0]][stat]}
        data[stat]["month"] = np.concatenate([np.full(len(parts[m][stat]["day"]), m) for m in months])
    with open(path, "wb") as f:
        pickle.dump((data, curves), f)


def chances(d, curves, stat, mean, kind):
    """The card's P(over) for each row at its three lines, as service.p_over works it out."""
    mean, sd = np.maximum(mean, service.LEAST), np.empty(len(mean))
    for month in set(d["month"]):
        here, (line, low, high) = d["month"] == month, curves[month, kind, stat]
        m = mean[here]
        inside = np.clip(m, low, high)
        sd[here] = np.sqrt(np.maximum(np.exp(np.polyval(line, np.log(inside))) * m / inside, m * 1.02))
    near = np.floor(d["last20"]) + 0.5
    lines = np.stack([near + k * STEP[stat] for k in (-1, 0, 1)], 1)
    var = np.maximum(sd * sd, mean * 1.02)
    r = mean * mean / (var - mean)
    return nbinom.sf(np.floor(lines), r[:, None], (r / (r + mean))[:, None]), lines, mean


def brier(p, lines, actual):
    miss = np.where(lines > 0, (p - (actual[:, None] > lines)) ** 2, np.nan)
    return np.nanmean(miss, 1)


def scaled(d, base, signal):
    """base x (1 + b x signal), each month with b from the months before; no signal, no change."""
    x, ok = base * np.nan_to_num(signal), np.isfinite(signal)
    out, used = base.copy(), {}
    for month in sorted(set(d["month"])):
        early = (d["month"] < month) & ok
        if early.any():
            used[month] = b = x[early] @ (d["actual"] - base)[early] / (x[early] @ x[early])
            here = d["month"] == month
            out[here] = base[here] + b * x[here]
    return out, used


def versions(d, stat):
    out = {}
    for when in WHEN:
        for name in ("own", "season", "last10", "blowout"):
            out[name, when] = (*scaled(d, d["shipped"], d[f"{'size' if name == 'blowout' else name} {when}"]), "shipped")
        if stat in service.OPPONENT_K:
            out["instead", when] = (*scaled(d, d["shipped"] - d["shift"], d[f"own {when}"]), "shipped")
        out["boosted", when] = d["boosted " + when], {}, when
    cold = (1 + d["last10 close"]) / (1 + d["season close"]) - 1
    out["no line", ""] = (*scaled(d, d["shipped"], cold), "shipped")
    return out


def score(path):
    with open(path, "rb") as f:
        data, curves = pickle.load(f)
    passed = []
    for stat, d in data.items():
        p, lines, mean = chances(d, curves, stat, d["shipped"], "shipped")
        base = {"brier": brier(p, lines, d["actual"]), "mae": abs(d["actual"] - mean)}
        both = np.isfinite(d["own close"]) & np.isfinite(d["own open"])
        print(f"\n===== {stat}  (gain over shipped, plus is better; [95% interval]; * excludes zero)")
        for label, low, high in SEASONS:
            here = both & (d["day"] >= low) & (d["day"] < high)
            print(f"  {label}: n={here.sum()} of {((d['day'] >= low) & (d['day'] < high)).sum()} with lines, "
                  f"shipped brier {base['brier'][here].mean():.5f} mae {base['mae'][here].mean():.4f}")
        edge = d["own close"]
        cuts = np.nanpercentile(edge[both & (d["day"] >= SEASONS[0][1])], (10, 90))
        for (name, when), (proj, used, kind) in versions(d, stat).items():
            p, _, m = chances(d, curves, stat, proj, kind)
            gain = {"brier": base["brier"] - brier(p, lines, d["actual"]), "mae": base["mae"] - abs(d["actual"] - m)}
            text, good = f"  {name:8}{when:6}", True
            for _, low, high in SEASONS:
                here = both & (d["day"] >= low) & (d["day"] < high)
                for measure, places in (("brier", 5), ("mae", 4)):
                    g = gain[measure][here]
                    lo, hi = interval(d["day"][here], g)
                    good &= bool(lo > 0) if measure == "brier" else bool(g.mean() >= 0)
                    text += f" | {g.mean():+.{places}f} [{lo:+.{places}f}, {hi:+.{places}f}]{'*' if lo > 0 or hi < 0 else ' '}"
            for side in (edge <= cuts[0], edge >= cuts[1]):
                here = both & (d["day"] >= SEASONS[0][1]) & side
                text += f" | {'low' if edge[here].mean() < 0 else 'high'} tenth {gain['brier'][here].mean():+.5f}"
            good &= name != "no line"
            print(text + (f" | b {list(used.values())[-1]:+.2f}" if used else "") + ("  PASS" if good else ""))
            passed += [f"{stat} {name} {when}"] if good else []
        for side, word in ((edge <= cuts[0], "lowest"), (edge >= cuts[1], "highest")):
            here = both & (d["day"] >= SEASONS[0][1]) & side
            print(f"  {word} tenth: implied {edge[here].mean():+.1%} against the usual; "
                  f"actual less shipped {(d['actual'] - mean)[here].mean():+.3f}")
    print("\npassed:", ", ".join(passed) or "none")


if __name__ == "__main__":
    if sys.argv[1] == "fit":
        fit(store.connect(), read_lines(sys.argv[2]), sys.argv[3])
    score(sys.argv[3])
