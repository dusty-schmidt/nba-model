"""Live over/under probabilities for a player's next game.

Tested walk-forward by research/projections.py, which calls this same code:

  mean    the last-20 average plus what gradient boosting expects on top of it, from the
          player's earlier games only: form, usage, minutes and rest (FEATURES)
  next    venue from the schedule; opponent x archetype effect on pts and reb
  out     for pts, reb and ast, a second model that also sees which regulars are missing; used
          only with a fresh injury list, because a wrong idea of who is out is worse than none
  spread  how far past projections of the same size missed, whoever they were for
  chance  a negative binomial with that mean and spread: whole numbers, never below zero

Models train over all available history and are cached in process until games are added. Live projection may use
full history; only the backtest has to stay blind.
"""
import collections
import logging
import math
import threading
import unicodedata
from datetime import date, timedelta

import numpy as np
from scipy.stats import nbinom
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import GroupKFold

from app import store
from app.matchups import service as matchups
from app.injuries import service as injuries
from app.projections import absences, opponent

WINDOW = 20
LONG = 60
MIN_PRIOR = 10
LEAST = 0.02  # a projection is never quite zero
BIG_ROLE = 20  # minutes a game: a teammate whose absence would be worth saying
# Passed research/projections.py for these stats.
OPPONENT_K = {"pts": (200, 400), "reb": (800, 200)}  # (k_opp, k_arch) from research/opptest.py
STATS = ("pts", "reb", "ast", "fg3m")
FEATURES = (
    "last20", "last10", "last5", "sd20", "trend", "mins20", "mins5", "mins1", "home", "arch",
    "season", "last60", "season_games", "rate_x_mins5", "rate_x_mins3", "rate_x_mins20",
    "fga_per_min", "fg3a_per_min", "fta_per_min", "fga_last5", "fg3a_last5", "fta_last5",
    "threes_from_attempts", "mins_sd", "mins3", "days_off", "back_to_back", "games_in_7_days")

log = logging.getLogger(__name__)
_lock = threading.Lock()
_cache = {}


def features(games, stat, upcoming=None):
    """One row of FEATURES for each game after the first MIN_PRIOR, from the games before it
    only. `upcoming` ({"date", "season", "home"}) adds a last row for a game not yet played;
    "pending" in it lists dates he is due to play before then, which count toward his rest."""
    n = len(games)
    rows = games + [upcoming] if upcoming else games
    i = np.arange(MIN_PRIOR, len(rows))
    if not len(i):
        return np.empty((0, len(FEATURES)))

    def column(key):
        return np.array([g[key] for g in games], dtype=float)

    def before(values, k):
        """Sum of the up to k values before each game, and how many there were."""
        total = np.concatenate([[0.0], np.cumsum(values)])
        start = np.maximum(i - k, 0)
        return total[i] - total[start], i - start

    def mean(values, k):
        total, count = before(values, k)
        return total / count

    def sd(values, k, ddof):
        total, count = before(values, k)
        squares, _ = before(values * values, k)
        return np.sqrt(np.maximum(squares - total * total / count, 0) / (count - ddof))

    value, mins = column(stat), column("mins")
    fga, fg3a, fta = column("fga"), column("fg3a"), column("fta")
    days = np.array([date.fromisoformat(g["date"][:10]).toordinal() for g in rows])
    seasons = np.array([g["season"] for g in rows])
    last20, last60 = mean(value, WINDOW), mean(value, LONG)
    opened = np.searchsorted(seasons, seasons[i])  # the player's first game of that season
    total = np.concatenate([[0.0], np.cumsum(value)])
    played = i - opened
    long_mins = before(mins, LONG)[0]
    rate = before(value, LONG)[0] / long_mins
    threes = np.zeros(len(i))
    if stat == "fg3m":  # recent attempts at a long-run percentage pulled toward the league's 35%
        percentage = (before(value, LONG)[0] + 0.35 * 60) / (before(fg3a, LONG)[0] + 60)
        threes = mean(fg3a, WINDOW) * percentage
    previous = days[i - 1]
    week = i - np.searchsorted(days[:n], days[i] - 7)
    if upcoming and upcoming.get("pending"):
        due = [date.fromisoformat(d).toordinal() for d in upcoming["pending"]]
        previous[-1] = max(due)
        week[-1] += sum(d >= days[-1] - 7 for d in due)
    days_off = np.minimum(days[i] - previous, 30)
    week = np.minimum(week, 5)
    return np.column_stack([
        last20, mean(value, 10), mean(value, 5), sd(value, WINDOW, 1), mean(value, 5) - last20,
        mean(mins, WINDOW), mean(mins, 5), mins[i - 1],
        [float(bool(rows[k]["home"])) for k in i], np.full(len(i), float(games[-1]["arch"])),
        (total[i] - total[opened] + 5 * last60) / (played + 5), last60, played,
        rate * mean(mins, 5), rate * mean(mins, 3), rate * mean(mins, WINDOW),
        before(fga, LONG)[0] / long_mins, before(fg3a, LONG)[0] / long_mins,
        before(fta, LONG)[0] / long_mins, mean(fga, 5), mean(fg3a, 5), mean(fta, 5),
        threes, sd(mins, WINDOW, 0), mean(mins, 3), days_off, days_off == 1, week])


def _load(con):
    rows = con.execute("""
        select l.espn_id, l.game_date, l.home_away, l.minutes,
               l.pts, l.reb, l.ast, l.fg3m, a.arch, l.season, l.fga, l.fg3a, l.fta
        from game_logs l
        left join player_archetypes a on a.espn_id = l.espn_id
        where l.source='official' and l.minutes > 0
        order by l.espn_id, l.game_date
    """).fetchall()
    per = collections.defaultdict(list)
    for pid, day, ha, mins, pts, reb, ast, fg3m, arch, season, fga, fg3a, fta in rows:
        per[pid].append({
            "date": day,
            "season": season,
            "home": ha == "H",
            "mins": float(mins or 0.0),
            "pts": float(pts or 0.0),
            "reb": float(reb or 0.0),
            "ast": float(ast or 0.0),
            "fg3m": float(fg3m or 0.0),
            "fga": float(fga or 0.0),
            "fg3a": float(fg3a or 0.0),
            "fta": float(fta or 0.0),
            "arch": -1 if arch is None else int(arch),
        })
    return per


def _booster():
    return HistGradientBoostingRegressor(max_iter=150, learning_rate=0.06, max_depth=4,
                                         min_samples_leaf=40, random_state=42)


def spread_curve(projected, actual, bins=25):
    """How the size of a projection's misses grows with the projection: a smooth line through
    bins of similar projections."""
    order = np.argsort(projected)
    groups = [g for g in np.array_split(order, bins) if len(g)]
    size = np.array([projected[g].mean() for g in groups])
    miss = np.array([((actual[g] - projected[g]) ** 2).mean() for g in groups])
    return np.polyfit(np.log(size), np.log(miss), 2), size[0], size[-1]


def spread(curve, mean):
    """The typical miss at this projection. Never tighter than chance alone would give."""
    least = mean * 1.02
    if curve is None:
        return math.sqrt(least)
    line, low, high = curve
    inside = min(max(mean, low), high)  # past the sizes seen, grow in proportion
    return math.sqrt(max(math.exp(np.polyval(line, math.log(inside))) * mean / inside, least))


def fit(per, missing=None):
    """Boosters and spreads from {player: games, oldest first}. With `missing` (Absences), also
    the models that see who was out."""
    out = {"models": {}, "with_out": {}, "spread": {}, "missing": missing}
    for stat in STATS:
        parts = [(pid, features(games, stat), [g[stat] for g in games[MIN_PRIOR:]])
                 for pid, games in per.items() if len(games) > MIN_PRIOR]
        if sum(len(y) for _, _, y in parts) < 1000:
            continue
        X = np.concatenate([x for _, x, _ in parts])
        actual = np.concatenate([y for _, _, y in parts])
        who = np.repeat([pid for pid, _, _ in parts], [len(y) for _, _, y in parts])
        extra = actual - X[:, 0]
        out["models"][stat] = _booster().fit(X, extra)
        if missing and stat in absences.STATS:
            gone = np.concatenate([missing.rows(pid, stat, MIN_PRIOR)[:len(y)]
                                   for pid, _, y in parts])
            out["with_out"][stat] = _booster().fit(np.hstack([X, gone]), extra)
        # Misses on games a model was fitted to look too small, so measure them on players
        # each model has not seen.
        projected = np.empty(len(actual))
        for seen, unseen in GroupKFold(5).split(X, groups=who):
            projected[unseen] = X[unseen, 0] + _booster().fit(X[seen], extra[seen]).predict(X[unseen])
        out["spread"][stat] = spread_curve(np.maximum(projected, LEAST), actual)
    return out


def train(con):
    """The models fitted over all history. Once games have been added they are fitted again, one fit
    at a time and in the background: until it is done, everyone gets the models from before."""
    games = con.execute("select count(*) from game_logs where source='official'").fetchone()[0]
    if not _cache:
        with _lock:
            if not _cache:
                _refit(con, games)
    elif _cache["games"] != games and _lock.acquire(blocking=False):
        threading.Thread(target=_refit_behind, args=(games,), daemon=True).start()
    return _cache


def _refit(con, games):
    global _cache
    # A new dict, because another request may still be reading the old one.
    _cache = {**fit(_load(con), absences.Absences(con)), "games": games}


def _refit_behind(games):
    """Runs with _lock held, and lets go of it."""
    try:
        if _cache["games"] != games:
            _refit(store.connect(), games)
    except Exception:
        log.exception("the models could not be fitted again; the ones from before stay")
    finally:
        _lock.release()


def expect(c, stat, X, gone=None):
    """The projection for each row of features; with `gone` (Absences rows), knowing who is out."""
    if gone is not None and stat in c["with_out"]:
        return X[:, 0] + c["with_out"][stat].predict(np.hstack([X, gone]))
    model = c["models"].get(stat)
    return X[:, 0] + (model.predict(X) if model else 0.0)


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


def project_many(con, pids, stats=STATS, on=None):
    """{player: projection and spread for the next game, or the game on the date `on`}, without
    those who have too little history. With a game on the schedule it uses that venue and opponent;
    without one it averages home and away."""
    c = train(con)
    per = _load(con)
    names = dict(con.execute("select espn_id, name from players"))
    listed = injuries.current(con)
    missing = c["missing"]
    out = {}
    for pid in pids:
        history = per.get(pid) or []
        if len(history) < MIN_PRIOR + 1:
            continue
        team, _ = matchups.current_team(con, pid)
        out[pid] = {"pid": pid, "name": names.get(pid, str(pid)), "arch": history[-1]["arch"],
                    "games": len(history), "log": history, "team": team,
                    "next": matchups.next_game(con, team, on) if team else None, "stats": {},
                    "injuries_as_of": None, "injuries_from": None, "status": None,
                    "joined": missing.games_with_team(pid) if missing else None, "out": [], "unsure": [], "mates": {}, "open": [],
                    "attended": missing.attendance(pid) if missing else []}
        if missing:
            out[pid]["mates"] = {p: names.get(p, str(p)) for p in missing.teammates(team) if p != pid}
        ahead = out[pid]["next"]
        out[pid]["pending"] = matchups.pending(con, team, ahead["date"]) if ahead else []
        known = injuries.about(listed, team, ahead and ahead["date"])
        status = known["status"] if known else {}
        out[pid]["status"] = status.get(pid)
        if known and missing and ahead:
            out[pid].update(injuries_as_of=known["as_of"], injuries_from=known["source"])
            out[pid]["out"] = [
                {"pid": p, "name": names.get(p, str(p)), "mins": round(mins)}
                for p, mins in missing.regulars_out(
                    team, {p for p, word in status.items() if injuries.is_out(word)}) if p != pid]
            out[pid]["unsure"] = [(names.get(p, str(p)), status[p].lower()) for p in missing.regulars_among(
                team, {p for p, word in status.items() if injuries.is_unsure(word)}, BIG_ROLE) if p != pid]
            out[pid]["open"] = [{"pid": p, "name": names.get(p, str(p)), "word": status[p]} for p in missing.regulars_among(
                team, {p for p, word in status.items() if injuries.is_open(word)}, absences.REGULAR) if p != pid]
    if not out:
        return out
    for stat in stats:
        shifts = {}
        asks = [(pid, None if r["arch"] == -1 else r["arch"], r["next"]["opp"])
                for pid, r in out.items() if r["next"]]
        if asks and stat in OPPONENT_K:
            shifts = opponent.upcoming(con, stat, asks, *OPPONENT_K[stat])
        rows = []
        for r in out.values():
            last = r["log"][-1]
            # With no game on the schedule: average home and away, two days after the last one.
            day = r["next"]["date"] if r["next"] else \
                (date.fromisoformat(last["date"][:10]) + timedelta(days=2)).isoformat()
            for home in ([r["next"]["ha"] == "H"] * 2 if r["next"] else (False, True)):
                rows.append(features(r["log"], stat, {
                    "date": day, "season": last["season"], "home": home,
                    "pending": [] if injuries.is_out(r["status"]) else r["pending"]})[-1])
        rows = np.array(rows)
        means = expect(c, stat, rows).reshape(-1, 2).mean(1)
        informed, other = means, {}
        if listed and stat in c["with_out"]:
            gone = np.repeat([missing.upcoming(pid, stat, [o["pid"] for o in r["out"]])
                              for pid, r in out.items()], 2, axis=0)
            informed = expect(c, stat, rows, gone).reshape(-1, 2).mean(1)
            other = _other_way(c, stat, rows, out)
        for (pid, r), plain, mean in zip(out.items(), means, informed):
            if not r["injuries_as_of"]:  # nothing known about this team's next game
                mean = plain
            shift = shifts.get(pid, 0.0)
            proj = max(float(mean) + shift, LEAST)
            r["stats"][stat] = {"proj": proj, "sd": spread(c["spread"].get(stat), proj),
                                "shift": shift, "out_shift": float(mean - plain)}
            if other.get(pid):  # the same model asked again with one teammate counted the other way
                r["stats"][stat]["other"] = {p: {"proj": (x := max(m + shift, LEAST)), "sd": spread(c["spread"].get(stat), x)}
                                             for p, m in other[pid].items()}
    return out


def _other_way(c, stat, rows, out):
    """{player: {teammate who may go either way: the projection's mean if he did the opposite of what is counted}}."""
    asks = [(k, pid, o["pid"]) for k, (pid, r) in enumerate(out.items()) for o in r["open"]]
    if not asks:
        return {}
    gone, found = [], collections.defaultdict(dict)
    for _, pid, mate in asks:
        counted = [o["pid"] for o in out[pid]["out"]]
        gone += [c["missing"].upcoming(pid, stat, [p for p in counted if p != mate] if mate in counted else counted + [mate])] * 2
    both = rows[[i for k, _, _ in asks for i in (2 * k, 2 * k + 1)]]
    for (_, pid, mate), mean in zip(asks, expect(c, stat, both, np.array(gone)).reshape(-1, 2).mean(1)):
        found[pid][mate] = float(mean)
    return found


def project(con, pid):
    return project_many(con, [pid]).get(pid)


def chance_over(res, stat, line):
    """P(over the line) from a projection."""
    return p_over(res["stats"][stat]["proj"], res["stats"][stat]["sd"], line)


def p_over(mean, sd, line):
    """P(stat > line). Stats are whole numbers, so "over 25" means 26 or more."""
    variance = max(sd * sd, mean * 1.02)
    r = mean * mean / (variance - mean)
    return float(nbinom.sf(math.floor(line), r, r / (r + mean)))


def next_game(pid):
    """The API's card: each stat's projection and spread, and P(over) at five lines around it.
    None if the player has too little history."""
    con = store.connect()
    res = project(con, pid)
    if res is None:
        return None
    out = {"pid": pid, "name": res["name"],
           "arch": res["arch"], "games": res["games"], "next": res["next"],
           **{k: res[k] for k in ("injuries_as_of", "injuries_from", "status", "joined", "out")}, "stats": {}}
    for stat, d in res["stats"].items():
        mu, sd = d["proj"], d["sd"]
        center = round(mu * 2) / 2.0
        lines = [round(center + off * 0.5, 1) for off in (-2, -1, 0, 1, 2)]
        out["stats"][stat] = {
            "proj": _rnd(mu, 2), "sd": _rnd(sd, 2), "opp_shift": _rnd(d["shift"], 2),
            "out_shift": _rnd(d["out_shift"], 2),
            "lines": [{"line": ln, "p": _rnd(chance_over(res, stat, ln), 3)}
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
