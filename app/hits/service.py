"""hits: how often a player's games finished over a line.

Counts every regular-season game the player appeared in (games they sat out are not in the
store), newest first. The "Last N" windows run across seasons.
"""
import math

from app import store

STATS = ("pts", "reb", "ast", "fg3m", "stl", "blk", "tov")
LAST = (5, 10, 20)


def _season(year):
    return f"{year - 1}-{str(year)[2:]}"  # 2027 -> "2026-27"


def _count(label, games, line):
    over = sum(g["value"] > line for g in games)
    push = sum(g["value"] == line for g in games)
    return {"label": label, "games": len(games), "over": over, "push": push,
            "under": len(games) - over - push}


def rates(pid, stat, line=None):
    """Counts over, on and under `line` for each window, with the games behind them.
    With no line, the half point above the last-20 average. None for an unknown player."""
    con = store.connect()
    player = con.execute("select name from players where espn_id=?", (pid,)).fetchone()
    if not player:
        return None
    games = [{"date": d, "season": s, "opp": opp, "ha": ha, "min": minutes, "value": int(v)}
             for d, s, opp, ha, minutes, v in con.execute(
                 f"select game_date, season, opponent, home_away, minutes, {stat} "
                 "from game_logs where espn_id=? and source='official' "
                 f"and {stat} is not null order by game_date desc, game_id desc", (pid,))]
    if line is None:
        recent = games[:20]
        line = math.floor(sum(g["value"] for g in recent) / len(recent)) + 0.5 if recent else 0.5
    # "This season" is the store's newest, even for a player who has not appeared in it.
    current = con.execute(
        "select max(season) from game_logs where source='official'").fetchone()[0]
    windows = [_count(f"Last {n}", games[:n], line) for n in LAST]
    windows += [_count(_season(y), [g for g in games if g["season"] == y], line)
                for y in (current, current - 1)] if current else []
    return {"pid": pid, "name": player[0], "stat": stat, "line": line, "windows": windows,
            "games": games[:20]}
