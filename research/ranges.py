"""Does a range of his own, or one for unsteady minutes, make a player's chances better? The method and the
rule to ship are in ranges.md. The projections are the shipped ones in every version; only the variance differs.

Usage: DATA_DIR=<a copy> python -m research.ranges fit|score <file for the predictions>
"""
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

K_GRID = (5, 10, 20, 40, 80, 160, 320, 640)
TUNING = ("2024-12", "2025-05")
VERSIONS = ("level", "player", "minutes", "both")
MINS, SD = service.FEATURES.index("mins20"), service.FEATURES.index("mins_sd")


def _month(month):
    """The shipped projections and variances for the month, and the misses known when it began."""
    before = {p: [g for g in gs if g["date"] < month] for p, gs in PER.items()}
    held, curve_of = [], service.spread_curve

    def keep(projected, actual, bins=25):  # fit() measures its range on these and does not return them
        held.append(projected)
        return curve_of(projected, actual, bins)

    service.spread_curve = keep
    fits = service.fit(before, MISSING)
    service.spread_curve = curve_of
    found = {}
    for stat, projected in zip([s for s in service.STATS if s in fits["spread"]], held):
        curve = fits["spread"][stat]
        old = [(p, n) for p, gs in before.items() if len(gs) > service.MIN_PRIOR for n in range(len(gs) - service.MIN_PRIOR)]
        assert len(old) == len(projected)
        new = [(p, n) for p, gs in PER.items() for n, g in enumerate(gs[service.MIN_PRIOR:]) if g["date"][:7] == month]

        def table(which, mean, plain):
            rows = np.array([X[p, stat][n] for p, n in which])
            played = [PER[p][n + service.MIN_PRIOR] for p, n in which]
            t = {"pid": np.array([p for p, _ in which]), "day": np.array([g["date"][:10] for g in played]),
                 "arch": np.array([g["arch"] for g in played]), "actual": np.array([g[stat] for g in played]),
                 "mean": mean, "plain": plain, "last20": rows[:, 0], "unsteady": rows[:, SD] / rows[:, MINS]}
            for key in ("mean", "plain"):
                t["var " + key] = np.array([service.spread(curve, m) ** 2 for m in t[key]])
            return {k: v[rows[:, MINS] >= MIN_AVG_MINUTES] for k, v in t.items()}

        rows = np.array([X[p, stat][n] for p, n in new])
        gone = np.array([GONE[p, stat][n] for p, n in new]) if stat in absences.STATS else None
        shift = np.array([EFFECTS.get(stat, {}).get((p, PER[p][n + service.MIN_PRIOR]["date"][:10]), 0.0) for p, n in new])
        plain = np.maximum(service.expect(fits, stat, rows) + shift, service.LEAST)
        mean = np.maximum(service.expect(fits, stat, rows, gone) + shift, service.LEAST)
        found[stat] = table(old, projected, projected), table(new, mean, plain)
    return month, found


def fit(con, path):
    global PER, X, GONE, MISSING, EFFECTS
    MISSING = absences.Absences(con)
    PER = {p: g for p, g in service._load(con).items() if len(g) > service.MIN_PRIOR}
    EFFECTS = {}
    for stat, ks in service.OPPONENT_K.items():
        EFFECTS[stat] = {}
        walk(games(con, stat), *ks, EFFECTS[stat])
    X = {(p, s): service.features(g, s) for p, g in PER.items() for s in service.STATS}
    GONE = {(p, s): MISSING.rows(p, s, service.MIN_PRIOR) for p in PER for s in absences.STATS}
    months = sorted({g["date"][:7] for gs in PER.values() for g in gs if g["date"][:7] >= WARM_UP})
    with multiprocessing.get_context("fork").Pool(4) as pool:
        data = dict(pool.imap_unordered(_month, months))
    with open(path, "wb") as f:
        pickle.dump(data, f)


def _ratio(miss, var, keys, wanted):
    """Total misses squared over total expected variance, for each wanted key; 1 where there is nothing yet."""
    return {k: miss[keys == k].sum() / var[keys == k].sum() if (keys == k).any() else 1.0 for k in wanted}


def his_own(old, new, k, old_factor=1.0, new_factor=1.0):
    """Each new row's factor from that player's earlier misses, pulled toward his archetype's."""
    var, miss = old["var plain"] * old_factor, (old["actual"] - old["plain"]) ** 2
    arch = _ratio(miss, var, old["arch"], set(new["arch"]))
    now, now_miss = new["var plain"] * new_factor, (new["actual"] - new["plain"]) ** 2
    out = np.empty(len(now))
    for pid in set(new["pid"]):
        was, here = old["pid"] == pid, np.flatnonzero(new["pid"] == pid)
        a, b = miss[was].sum(), var[was].sum()
        for i in here:  # and his games earlier this month
            early = here[new["day"][here] < new["day"][i]]
            v = new["var mean"][i] * (new_factor if np.isscalar(new_factor) else new_factor[i])
            out[i] = (a + now_miss[early].sum() + k * v * arch[new["arch"][i]]) / (b + now[early].sum() + k * v)
    return out


def unsteady(old, new, bins=10):
    """The factor each row's minutes ask for, from a line through bins of earlier games: (old rows', new rows')."""
    order = np.array_split(np.argsort(old["unsteady"]), bins)
    miss = (old["actual"] - old["plain"]) ** 2
    x = [old["unsteady"][g].mean() for g in order]
    line = np.polyfit(x, [np.log(miss[g].sum() / old["var plain"][g].sum()) for g in order], 1)
    return tuple(np.exp(np.polyval(line, np.clip(t["unsteady"], x[0], x[-1]))) for t in (old, new))


def variances(old, new, k):
    """{version: variance of each new row}, before the floor."""
    base = new["var mean"]
    miss = (old["actual"] - old["plain"]) ** 2
    was, now = unsteady(old, new)
    return {"shipped": base, "level": base * miss.sum() / old["var plain"].sum(),
            "player": base * his_own(old, new, k), "minutes": base * now,
            "both": base * now * his_own(old, new, k, was, now)}


def spreadout(mean, var):
    """The negative binomial's (r, p), as service.p_over works them out."""
    r = mean * mean / (np.maximum(var, mean * 1.02) - mean)
    return r, r / (r + mean)


def log_score(d, var):
    return -nbinom.logpmf(d["actual"], *spreadout(d["mean"], var))


def misses(d, stat, var):
    """Squared error of the chance at each of the three lines, and the lines."""
    near = np.floor(d["last20"]) + 0.5
    lines = np.stack([near + k * STEP[stat] for k in (-1, 0, 1)], 1)
    r, p = spreadout(d["mean"], var)
    over = nbinom.sf(np.floor(lines), r[:, None], p[:, None])
    return np.where(lines > 0, (over - (d["actual"][:, None] > lines)) ** 2, np.nan), lines


def score(path):
    with open(path, "rb") as f:
        data = pickle.load(f)
    passed = []
    for stat in service.STATS:
        months = [m for m in sorted(data) if TUNING[0] <= m < TUNING[1]]
        tried = {k: np.concatenate([log_score(new, new["var mean"] * his_own(old, new, k))
                                    for old, new in (data[m][stat] for m in months)]).mean() for k in K_GRID}
        k = min(tried, key=tried.get)
        parts = {m: (data[m][stat][1], variances(*data[m][stat], k)) for m in sorted(data) if m >= SEASONS[0][1]}
        d = {c: np.concatenate([new[c] for new, _ in parts.values()]) for c in next(iter(parts.values()))[0]}
        var = {v: np.concatenate([x[v] for _, x in parts.values()]) for v in ("shipped", *VERSIONS)}
        sq = {v: misses(d, stat, var[v]) for v in var}
        brier = {v: np.nanmean(sq[v][0], 1) for v in var}
        logs = {v: log_score(d, var[v]) for v in var}
        season = [(d["day"] >= low) & (d["day"] < high) for _, low, high in SEASONS]
        print(f"\n===== {stat}: K={k}   (gains over shipped, plus is better; * the 95% interval excludes zero)")
        print("  shipped: " + "  ".join(f"{label} n={s.sum()} brier {brier['shipped'][s].mean():.5f} mae "
              f"{abs(d['actual'] - d['mean'])[s].mean():.4f}" for (label, *_), s in zip(SEASONS, season)))

        def gain(a, b, by="day", here=slice(None)):
            g = a[here] - b[here]
            lo, hi = interval(d[by][here], g)
            return lo > 0, f"{g.mean():+.5f} [{lo:+.5f}, {hi:+.5f}]{'*' if lo > 0 or hi < 0 else ' '}"

        good = {}
        for v in VERSIONS:
            checks = [gain(brier["shipped"], brier[v], here=s) for s in season]
            checks += [gain(brier["level"], brier[v]), gain(brier["shipped"], brier[v], "pid")]
            good[v] = all(ok for ok, _ in checks)
            floor = (var[v] < d["mean"] * 1.02).mean()
            print(f"  {v:8}" + " | ".join(t for _, t in checks) + f" | floor {floor:.0%}" + ("  PASS" if good[v] else ""))
            print("          log score " + " | ".join(gain(logs["shipped"], logs[v], here=s)[1] for s in season)
                  + " | over level " + gain(logs["level"], logs[v])[1])
        for one in ("player", "minutes"):
            print(f"  both over {one}: {gain(brier[one], brier['both'])[1]}")
        passed += [f"{stat} {v}" for v in VERSIONS[1:] if good[v]]
        off = abs(sq["shipped"][1] - d["mean"][:, None]) / np.sqrt(d["var mean"])[:, None]
        for low, high in ((0, .25), (.25, .5), (.5, 1), (1, 9)):
            here = (off >= low) & (off < high) & np.isfinite(sq["shipped"][0])
            print(f"  lines {low}-{high} ranges away ({here.sum()}): " + "  ".join(
                f"{v} {(sq['shipped'][0] - sq[v][0])[here].mean():+.5f}" for v in VERSIONS))
        for name, by in (("his own misses", var["player"] / var["shipped"]), ("his minutes", d["unsteady"])):
            cuts = np.quantile(by, (.2, .8))
            for word, here in ((f"steadiest fifth by {name}", by <= cuts[0]), (f"swingiest fifth by {name}", by >= cuts[1])):
                text = f"  {word}: missed by {np.sqrt(((d['actual'] - d['mean'])[here] ** 2).mean()):.2f}"
                for v in ("shipped", "level", "player", "minutes", "both"):
                    r, p = spreadout(d["mean"][here], var[v][here])
                    a = d["actual"][here]
                    # the share a perfect range would put inside differs by game because results are whole numbers
                    low, high = nbinom.ppf(.1, r, p), nbinom.ppf(.9, r, p)
                    should = nbinom.cdf(high, r, p) - nbinom.cdf(low - 1, r, p)
                    text += f" | {v} range {np.sqrt(np.maximum(var[v][here], d['mean'][here] * 1.02).mean()):.2f}, middle {should.mean():.0%}->{((a >= low) & (a <= high)).mean():.0%}"
                print(text)
        # Does swinging last? Each player's misses against expected, one season and the next.
        a = [{p: ((d["actual"] - d["plain"])[s & (d["pid"] == p)] ** 2).sum() / d["var plain"][s & (d["pid"] == p)].sum()
              for p in set(d["pid"][s]) if (s & (d["pid"] == p)).sum() >= 20} for s in season]
        shared = sorted(set(a[0]) & set(a[1]))
        print(f"  swing in 2025-26 against 2026-27: correlation {np.corrcoef([a[0][p] for p in shared], [a[1][p] for p in shared])[0, 1]:.2f} ({len(shared)} players)")
    print("\npassed:", ", ".join(passed) or "none")


if __name__ == "__main__":
    print("store:", store.db_path())
    if sys.argv[1] == "fit":
        fit(store.connect(), sys.argv[2])
    score(sys.argv[2])
