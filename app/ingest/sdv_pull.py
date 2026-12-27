"""Daily pull from the sportsdataverse data releases (NBA.com box scores, published on GitHub),
checked against ESPN.

The files use NBA.com's player and game ids, so their rows go straight into the store as
source='official'. Only rows the store does not have are added; stored rows are never rewritten,
except games added from ESPN on the night (results.py), which are replaced once both files have them.
The files can miss later stat corrections, so in the daily pull ESPN's number wins wherever
the two differ on a new row. A night ESPN cannot check is left for the next run.

Modes:
  (none)     this season's new games; exits 1 if ESPN could not check a night, if the store lacks
             games ESPN says were finished yesterday, or if the files are days behind
  backfill   add what is missing from the two finished seasons before this one (no ESPN check)

Usage: uv run --group ingest python -m app.ingest.sdv_pull [backfill]
"""
import io
import math
import re
import sys
import unicodedata
from datetime import date, timedelta

import requests

from app import store
from app.ingest import espn_client
from app.injuries import service as injuries

RELEASES = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
FILES = {"player_boxscores": ("nba_stats_player_boxscores", "player_boxscores_{}.parquet"),
         "team_boxscores": ("nba_stats_team_boxscores", "team_boxscores_{}.parquet"),
         "schedules": ("nba_stats_schedules", "nba_schedule_{}.parquet")}
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
REGULAR = "2"
# store column -> file column, for the stats both sources count
COUNTS = {"fgm": "field_goals_made", "fga": "field_goals_attempted",
          "fg3m": "three_pointers_made", "fg3a": "three_pointers_attempted",
          "ftm": "free_throws_made", "fta": "free_throws_attempted",
          "oreb": "rebounds_offensive", "dreb": "rebounds_defensive", "reb": "rebounds_total",
          "ast": "assists", "stl": "steals", "blk": "blocks", "tov": "turnovers",
          "pf": "fouls_personal", "pts": "points", "plus_minus": "plus_minus_points"}
PERCENTAGES = {"fg_pct": ("fgm", "fga"), "fg3_pct": ("fg3m", "fg3a"), "ft_pct": ("ftm", "fta")}


def season_of(day):
    """Seasons are named by their ending year; a new one starts in the autumn."""
    return day.year + (day.month >= 9)


def download(kind, season):
    """One release file as a list of rows; empty if that season has no file yet."""
    import pyarrow.parquet  # ingest group only

    tag, name = FILES[kind]
    r = requests.get(f"{RELEASES}/{tag}/{name.format(season)}", timeout=120)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return pyarrow.parquet.read_table(io.BytesIO(r.content)).to_pylist()


def norm(name):
    """A name both sources agree on: no accents, punctuation or suffix."""
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[.'’-]", "", text)
    return re.sub(r" (jr|sr|ii|iii|iv|v)$", "", text).strip()


def read_line(line):
    """One player's line in an ESPN box score as {store column: value}."""
    row = {col: float(line[key]) for key, col in {
        "PTS": "pts", "REB": "reb", "AST": "ast", "TO": "tov", "STL": "stl", "BLK": "blk",
        "OREB": "oreb", "DREB": "dreb", "PF": "pf", "+/-": "plus_minus"}.items()}
    for key, (made, tried) in {"FG": ("fgm", "fga"), "3PT": ("fg3m", "fg3a"),
                               "FT": ("ftm", "fta")}.items():
        row[made], row[tried] = (float(v) for v in line[key].split("-"))
    return row


def read_summary(summary):
    """ESPN's box score as {name: {store column: value}}, for those who played."""
    out = {}
    for team in summary["boxscore"]["players"]:
        block = team["statistics"][0]
        for athlete in block["athletes"]:
            if not athlete["stats"]:
                continue
            line = dict(zip(block["names"], athlete["stats"]))
            out[norm(athlete["athlete"]["displayName"])] = read_line(line)
    return out


def finished(day):
    """ESPN's regular-season games that are over, for one date."""
    events = espn_client._get(f"{ESPN}/scoreboard", dates=day.replace("-", ""))["events"]
    return [e for e in events
            if e["season"]["type"] == 2 and e["status"]["type"]["completed"]]


def summary(event):
    return espn_client._get(f"{ESPN}/summary", event=event["id"])


def espn_night(day):
    """(regular-season games finished that day, every player's line) from ESPN."""
    finals, lines = finished(day), {}
    for event in finals:
        lines.update(read_summary(summary(event)))
    return len(finals), lines


def _minutes(text):
    minutes, _, seconds = str(text or "").partition(":")
    return int(float(minutes or 0)) + int(seconds or 0) / 60


def _round(value, places=0):
    """Halves go up, as on NBA.com (Python's round() sends them to the even digit)."""
    return math.floor(value * 10 ** places + 0.5) / 10 ** places


def percentages(row):
    for column, (made, tried) in PERCENTAGES.items():
        row[column] = _round(row[made] / row[tried], 3) if row[tried] else 0.0


def _game_info(box, schedule, season):
    """What a box score row lacks: date, venue, opponent and result."""
    game = schedule[int(box["game_id"])]
    home = box["side"] == "home"
    mine, theirs = ("home", "away") if home else ("away", "home")
    return {"game_id": int(box["game_id"]), "season": season,
            "game_date": str(game["game_date"])[:10], "home_away": "H" if home else "A",
            "team": game[f"{mine}_team_abbreviation"],
            "opponent": game[f"{theirs}_team_abbreviation"], "wl": game[f"{mine}_wl"]}


def new_rows(con, season):
    """([(player's name, game_logs row)], [team_games row]) the store does not have yet, or has
    only from ESPN on the night."""
    schedule = {int(g["game_id"]): g for g in download("schedules", season)}
    have = set(con.execute("select espn_id, game_id from game_logs where source='official' "
                           "and season=? and game_id not in (select game_id from early_games)",
                           (season,)))
    have_teams = set(con.execute("select team_id, game_id from team_games where season=? and "
                                 "game_id not in (select game_id from early_games)", (season,)))
    players, teams = [], []
    for box in download("player_boxscores", season):
        key = (box["person_id"], int(box["game_id"]))
        if str(box["season_type_id"]) != REGULAR or key in have or not _minutes(box["minutes"]):
            continue
        info = _game_info(box, schedule, season)
        row = {"espn_id": key[0], "game_id": key[1], "source": "official", "season": season,
               "season_type": "Regular Season", "game_date": info["game_date"],
               "home_away": info["home_away"], "opponent": info["opponent"],
               "result": info["wl"], "minutes": _round(_minutes(box["minutes"])),
               **{col: float(box[theirs]) for col, theirs in COUNTS.items()}}
        percentages(row)
        players.append((f"{box['first_name']} {box['family_name']}".strip(), row))
    for box in download("team_boxscores", season):
        if str(box["season_type_id"]) != REGULAR or \
                (box["team_id"], int(box["game_id"])) in have_teams:
            continue
        info = _game_info(box, schedule, season)
        link = "vs." if info["home_away"] == "H" else "@"
        teams.append({"team_id": box["team_id"], "game_id": info["game_id"], "season": season,
                      "game_date": info["game_date"],
                      "matchup": f"{info['team']} {link} {info['opponent']}",
                      "home_away": info["home_away"], "wl": info["wl"],
                      **{col: float(box[COUNTS[col]])
                         for col in ("pts", "fga", "fta", "oreb", "reb", "tov")}})
    # An early game waits until both files have it, so it is never half replaced.
    early = {g for (g,) in con.execute("select game_id from early_games")}
    early -= {row["game_id"] for _, row in players} & {row["game_id"] for row in teams}
    return ([p for p in players if p[1]["game_id"] not in early],
            [t for t in teams if t["game_id"] not in early])


def check(players, teams):
    """Put ESPN's numbers into new rows. Returns (players, teams, nights left for later)."""
    skipped = set()
    for day in sorted({row["game_date"] for _, row in players}):
        try:
            _, lines = espn_night(day)
        except Exception as e:
            print(f"  {day}: ESPN check failed, left for the next run: {e}", flush=True)
            skipped.add(day)
            continue
        fixed = unmatched = 0
        for name, row in (p for p in players if p[1]["game_date"] == day):
            line = lines.get(norm(name))
            if line is None:
                unmatched += 1
                continue
            differing = {k: v for k, v in line.items() if row[k] != v}
            fixed += len(differing)
            row.update(differing)
            percentages(row)
        print(f"  {day}: {fixed} values corrected from ESPN, {unmatched} players not found there",
              flush=True)
    return ([p for p in players if p[1]["game_date"] not in skipped],
            [t for t in teams if t["game_date"] not in skipped], skipped)


def save(con, players, teams):
    for game in {row["game_id"] for row in teams}:
        if con.execute("delete from early_games where game_id=?", (game,)).rowcount:
            con.execute("delete from game_logs where game_id=? and source='official'", (game,))
            con.execute("delete from team_games where game_id=?", (game,))
            con.execute("delete from held_players where game_id=?", (game,))
    for name, row in players:
        con.execute("insert or ignore into players(espn_id, name) values(?, ?)",
                    (row["espn_id"], name))
        store.upsert_game(con, row)
    for row in teams:
        store.upsert_team_game(con, row)
    con.commit()
    print(f"added {len(players)} player games, {len(teams)} team games", flush=True)


def save_schedule(con, season):
    """Replace the season's regular-season schedule: games get moved."""
    games = [g for g in download("schedules", season) if g["season_type"] == "regular-season"]
    if not games:
        return
    con.execute("delete from schedule where season=?", (season,))
    con.executemany(
        "insert into schedule(game_id, season, game_date, home, away) values(?,?,?,?,?)",
        [(int(g["game_id"]), season, str(g["game_date"])[:10], g["home_team_abbreviation"],
          g["away_team_abbreviation"]) for g in games])
    con.commit()


def daily(con, today):
    season = season_of(today)
    save_schedule(con, season)
    # A game dated today may still be going, and a stored row is never rewritten.
    players, teams = new_rows(con, season)
    players, teams, skipped = check([p for p in players if p[1]["game_date"] < today.isoformat()],
                                    [t for t in teams if t["game_date"] < today.isoformat()])
    save(con, players, teams)
    if skipped:
        return 1
    oldest = con.execute("select min(game_date) from team_games join early_games using(game_id)").fetchone()[0]
    if oldest and oldest < (today - timedelta(days=1)).isoformat():
        print(f"the files still lack games from {oldest}; ESPN's numbers stand in for them", flush=True)
        return 1
    yesterday = (today - timedelta(days=1)).isoformat()
    finals, _ = espn_night(yesterday)
    # Player and team rows come from separate files, so either can be late.
    have = min(con.execute(f"select count(distinct game_id) from {table} where game_date=?",
                           (yesterday,)).fetchone()[0] for table in ("game_logs", "team_games"))
    if have < finals:
        print(f"the store has {have} of the {finals} games finished {yesterday}", flush=True)
        return 1
    return 0


def keep_injury_list(con):
    """A copy near tip-off every day, to check later against who really sat out."""
    try:
        injuries.fetch(con)
    except OSError as error:
        print(f"no injury list kept: {error}", flush=True)


def backfill(con, seasons):
    for season in seasons:
        print(f"season {season}:", flush=True)
        save(con, *new_rows(con, season))
    return 0


def main():
    con = store.connect()
    season = season_of(date.today())
    if sys.argv[1:] == ["backfill"]:
        return backfill(con, [season - 2, season - 1])
    if sys.argv[1:]:
        sys.exit(__doc__.split("Usage: ")[1].strip())
    keep_injury_list(con)
    return daily(con, date.today())


if __name__ == "__main__":
    sys.exit(main())
