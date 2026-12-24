"""Live over/under probabilities for a player's next game.

Implements the strategy validated walk-forward in research/projections.py:

  mean    gradient boosting on strictly-prior-game features for
          pts/reb/ast; plain 20-game rolling mean for fg3m, where the
          booster fitted shot noise and lost to the rolling mean
  spread  the player's own residual sd against the rolling mean,
          shrunk toward their archetype's pooled residual sd
          (K=25 pseudo-games)
  tails   the archetype's real misses; a normal curve only if it has too few
  next    venue from the schedule; opponent x archetype effect on pts and reb

Models train once over all available history and are cached in
process. Live projection may use full history; only the backtest has
to stay blind.
"""
import collections
import math
import threading
import unicodedata
from statistics import NormalDist

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from app import store
from app.matchups import service as matchups
from app.projections import opponent

ND = NormalDist()
WINDOW = 20
MIN_PRIOR = 10
K_SD = 25.0
EPS = 1e-3
EMP_MIN = 200
# Passed research/projections.py for these stats.
OPPONENT_K = {"pts": (200, 400), "reb": (800, 200)}  # (k_opp, k_arch) from research/opptest.py
STATS = ("pts", "reb", "ast", "fg3m")
LEARNED = {"pts": True, "reb": True, "ast": True, "fg3m": False}

_lock = threading.Lock()
_cache = {}


def _features(hist, stat, arch, home):
    """Feature row identical to projections.features()."""
    values = np.array([h[stat] for h in hist[-WINDOW:]], dtype=float)
    mins = np.array([h["mins"] for h in hist[-WINDOW:]], dtype=float)
    roll20 = float(values.mean())
    roll10 = float(values[-10:].mean()) if len(values) >= 10 else roll20
    roll5 = float(values[-5:].mean()) if len(values) >= 5 else roll20
    sd20 = float(values.std(ddof=1)) if len(values) > 2 else 0.0
    return [
        roll20, roll10, roll5, sd20, roll5 - roll20,
        float(mins.mean()), float(mins[-5:].mean()), float(mins[-1]),
        float(bool(home)), float(arch),
    ], roll20


def _load(con):
    rows = con.execute("""
        select l.espn_id, l.game_date, l.home_away, l.minutes,
               l.pts, l.reb, l.ast, l.fg3m, a.arch
        from game_logs l
        left join player_archetypes a on a.espn_id = l.espn_id
        where l.source='official' and l.minutes > 0
        order by l.espn_id, l.game_date
    """).fetchall()
    per = collections.defaultdict(list)
    for pid, date, ha, mins, pts, reb, ast, fg3m, arch in rows:
        per[pid].append({
            "date": date,
            "home": ha == "H",
            "mins": float(mins or 0.0),
            "pts": float(pts or 0.0),
            "reb": float(reb or 0.0),
            "ast": float(ast or 0.0),
            "fg3m": float(fg3m or 0.0),
            "arch": -1 if arch is None else int(arch),
        })
    return per


def fit(per):
    """Boosters and pooled residual statistics from {player: games, oldest first}."""
    out = {"models": {}, "arch_sd": {}, "emp": {}, "player_resid": {}}
    for stat in STATS:
        X, y = [], []
        sq = collections.defaultdict(float)
        n = collections.defaultdict(int)
        emp = collections.defaultdict(list)
        for pid, games in per.items():
            hist = []
            resid = []
            for g in games:
                if len(hist) >= MIN_PRIOR:
                    feats, roll20 = _features(hist, stat, g["arch"], g["home"])
                    r = g[stat] - roll20
                    X.append(feats)
                    y.append(r)
                    sq[g["arch"]] += r * r
                    n[g["arch"]] += 1
                    emp[g["arch"]].append(r)
                    resid.append(r)
                hist.append(g)
            if len(resid) >= 5:
                out["player_resid"][(pid, stat)] = resid[-400:]
        if LEARNED[stat] and len(X) >= 1000:
            model = HistGradientBoostingRegressor(
                max_iter=150, learning_rate=0.06, max_depth=4,
                min_samples_leaf=40, random_state=42)
            model.fit(np.array(X, dtype=float), np.array(y, dtype=float))
            out["models"][stat] = model
        out["arch_sd"][stat] = {a: float(np.sqrt(sq[a] / n[a])) for a in n if n[a] >= 20}
        out["emp"][stat] = {a: np.sort(np.array(v, dtype=float))
                            for a, v in emp.items() if len(v) >= EMP_MIN}
    return out


def train(con):
    """Fit once over all history, then cache."""
    with _lock:
        if not _cache.get("ready"):
            _cache.clear()
            _cache.update(fit(_load(con)))
            _cache["ready"] = True
        return _cache


def estimate(c, stat, items):
    """[(mean, spread)] for items of (player, games so far, archetype, home). Home None means
    the venue is unknown: average home and away."""
    rows, bases = [], []
    for _, history, arch, home in items:
        for venue in ((False, True) if home is None else (home, home)):
            feats, roll20 = _features(history, stat, arch, venue)
            rows.append(feats)
        bases.append(roll20)
    if stat in c["models"] and rows:
        learned = c["models"][stat].predict(np.array(rows, dtype=float)).reshape(-1, 2).mean(1)
    else:
        learned = np.zeros(len(items))
    out = []
    for (pid, _, arch, _), base, extra in zip(items, bases, learned):
        arch_sd = c["arch_sd"][stat].get(arch)
        if arch_sd is None and c["arch_sd"][stat]:
            arch_sd = float(np.median(list(c["arch_sd"][stat].values())))
        arch_sd = arch_sd or 1.0
        resid = c["player_resid"].get((pid, stat))
        if resid and len(resid) >= 5:
            w = len(resid) / (len(resid) + K_SD)
            sd = float(np.sqrt(w * float(np.var(resid, ddof=1)) + (1.0 - w) * arch_sd * arch_sd))
        else:
            sd = arch_sd
        out.append((float(base + extra), sd))
    return out


def resolve(con, name):
    """Player id for a name, preferring the row that has official logs.

    players holds duplicate rows for the same human: an ASCII spelling
    with zero official games and the accented real one. Pick by log
    count so the lookup cannot land on the empty row.
    """
    def norm(text):
        stripped = unicodedata.normalize("NFKD", text or "")
        return "".join(c for c in stripped
                       if not unicodedata.combining(c)).lower()

    target = norm(name)
    rows = [pid for pid, nm in con.execute(
        "select espn_id, name from players").fetchall()
        if norm(nm) == target]
    if not rows:
        rows = [pid for pid, nm in con.execute(
            "select espn_id, name from players").fetchall()
            if target in norm(nm)]
    best = None
    for pid in rows:
        n = con.execute(
            "select count(*) from game_logs where espn_id=? and "
            "source='official' and minutes>0", (pid,)).fetchone()[0]
        if best is None or n > best[1]:
            best = (pid, n)
    return best[0] if best and best[1] > 0 else None


def project_many(con, pids, stats=STATS):
    """{player: next-game projection and spread}, without those who have too little history. With
    a game on the schedule it uses that venue and opponent; without one it averages home and away."""
    c = train(con)
    per = _load(con)
    names = dict(con.execute("select espn_id, name from players"))
    out = {}
    for pid in pids:
        history = per.get(pid) or []
        if len(history) < MIN_PRIOR + 1:
            continue
        team, _ = matchups.current_team(con, pid)
        out[pid] = {"pid": pid, "name": names.get(pid, str(pid)), "arch": history[-1]["arch"],
                    "games": len(history), "log": history, "team": team,
                    "next": matchups.next_game(con, team) if team else None, "stats": {}}
    if not out:
        return out
    for stat in stats:
        shifts = {}
        asks = [(pid, None if r["arch"] == -1 else r["arch"], r["next"]["opp"])
                for pid, r in out.items() if r["next"]]
        if asks and stat in OPPONENT_K:
            shifts = opponent.upcoming(con, stat, asks, *OPPONENT_K[stat])
        items = [(pid, r["log"], r["arch"], r["next"]["ha"] == "H" if r["next"] else None)
                 for pid, r in out.items()]
        for (pid, *_), (proj, sd) in zip(items, estimate(c, stat, items)):
            shift = shifts.get(pid, 0.0)
            out[pid]["stats"][stat] = {"proj": proj + shift, "sd": sd, "shift": shift}
    return out


def project(con, pid):
    return project_many(con, [pid]).get(pid)


def chance_over(con, res, stat, line):
    """P(over the line) from a projection. Stats are whole numbers, so "over 25" means 26 or
    more: read it at 25.5. Misses are lopsided, so use the archetype's real ones."""
    d = res["stats"][stat]
    return p_over(d["proj"], d["sd"], math.floor(line) + 0.5,
                  train(con)["emp"][stat].get(res["arch"]))


def p_over(mu, sd, line, emp=None):
    """P(stat > line) from a normal, or an empirical residual sample."""
    if emp is not None and len(emp) >= EMP_MIN:
        return float((emp > (line - mu)).mean())
    if not sd or sd <= 0:
        return 0.5
    return 1.0 - ND.cdf((line - mu) / sd)



def next_game(pid):
    """The API's card: each stat's projection and spread, and P(over) at five lines around it.
    None if the player has too little history."""
    con = store.connect()
    res = project(con, pid)
    if res is None:
        return None
    out = {"pid": pid, "name": res["name"],
           "arch": res["arch"], "games": res["games"], "next": res["next"], "stats": {}}
    for stat, d in res["stats"].items():
        mu, sd = d["proj"], d["sd"]
        center = round(mu * 2) / 2.0
        lines = [round(center + off * 0.5, 1) for off in (-2, -1, 0, 1, 2)]
        out["stats"][stat] = {
            "proj": _rnd(mu, 2), "sd": _rnd(sd, 2), "opp_shift": _rnd(d["shift"], 2),
            "lines": [{"line": ln, "p": _rnd(chance_over(con, res, stat, ln), 3)}
                      for ln in lines],
        }
    return out


def _rnd(v, n):
    return round(v, n) if v is not None else None

if __name__ == "__main__":
    con = store.connect()
    for name in ("Luka Doncic", "Nikola Jokic", "Rudy Gobert"):
        pid = resolve(con, name)
        if pid is None:
            print(name, "not found")
            continue
        res = project(con, pid)
        if res is None:
            print(name, "insufficient history")
            continue
        parts = []
        for stat in STATS:
            d = res["stats"][stat]
            parts.append("%s %.1f+-%.1f" % (stat, d["proj"], d["sd"]))
        print("%-16s arch %2d | %s" % (name, res["arch"], "  ".join(parts)))
        pts = res["stats"]["pts"]
        line = round(pts["proj"] * 2) / 2.0
        print("   P(pts > %.1f) = %.3f" % (
            line, p_over(pts["proj"], pts["sd"], line)))
