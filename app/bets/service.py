"""bets: DraftKings' lines ranked by value, which is the model's chance of winning a bet minus
the chance its price needs to break even.

A player is rated only when their next game in the store is the game the line is for. Others are
listed as unrated, never guessed.
"""
import collections
import re
import unicodedata
from datetime import date

from app import store
from app.bets import feed
from app.config import settings
from app.projections import service as projections

STATS = tuple(feed.MARKETS)
FAR_FROM_BOOK = 0.10
AWAY_DAYS = 10
SUFFIX = re.compile(r" (jr|sr|ii|iii|iv|v)$")


def break_even(price):
    """How often a bet at this American price must win to break even."""
    return -price / (100 - price) if price < 0 else 100 / (100 + price)


def _plain(name):
    """A name without accents, punctuation, case or Jr./III, which the two sources write differently."""
    letters = (c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    text = re.sub(r"[^a-z ]", "", "".join(letters).lower().replace("-", " "))
    return SUFFIX.sub("", " ".join(text.split()))


def _candidates(con):
    """{plain name: [player ids]} for everyone who has played."""
    out = collections.defaultdict(list)
    for pid, name in con.execute(
            "select espn_id, name from players where espn_id in "
            "(select espn_id from game_logs where source='official' and minutes > 0)"):
        out[_plain(name)].append(pid)
    return out


def _chances(res, con, stat, line):
    """Chance of winning each side, leaving out pushes on a whole-number line."""
    over = projections.chance_over(con, res, stat, line)
    under = 1 - projections.chance_over(con, res, stat, line - 1 if line == int(line) else line)
    total = over + under
    return {"over": over / total, "under": under / total} if total else None


def _notes(bet, book, log, today):
    notes = []
    mins = [g["mins"] for g in log]
    recent, before = mins[-3:], mins[-13:-3]
    if len(before) >= 5:
        now3, usual = sum(recent) / len(recent), sum(before) / len(before)
        if now3 < 0.8 * usual or now3 > 1.25 * usual:
            notes.append(f"{now3:.0f} minutes a game in the last 3, {usual:.0f} in the "
                         f"{len(before)} before")
    last = log[-1]["date"][:10]
    if (date.fromisoformat(today) - date.fromisoformat(last)).days > AWAY_DAYS:
        notes.append(f"last played {last}")
    if book is not None and bet["chance"] - book > FAR_FROM_BOOK:
        notes.append(f"far from the book, which says about {book:.0%}: look for news first")
    if bet["stat"] == "fg3m" and bet["side"] == "over" and bet["chance"] >= 0.6:
        notes.append("three-point overs this likely hit about half the time in testing")
    return notes


def _rate(con, stat, res, tip, line, over, under):
    chances = _chances(res, con, stat, line)
    prices = {side: price for side, price in (("over", over), ("under", under)) if price is not None}
    if not chances or not prices:
        return None
    side = max(prices, key=lambda s: chances[s] - break_even(prices[s]))
    need = break_even(prices[side])
    # Both prices together add up to more than 100%: the book's cut. Take it out for its own view.
    book = need / sum(map(break_even, prices.values())) if len(prices) == 2 else None
    won = [(g[stat] > line) if side == "over" else (g[stat] < line) for g in res["log"][-20:]]
    bet = {"pid": res["pid"], "name": res["name"], "stat": stat, "team": res["team"],
           "opp": res["next"]["opp"], "ha": res["next"]["ha"], "tip": tip, "line": line,
           "side": side, "price": prices[side], "chance": chances[side], "need": need,
           "proj": round(res["stats"][stat]["proj"], 1),
           "last10": sum(won[-10:]), "last20": sum(won), "games": len(won)}
    bet["notes"] = _notes(bet, book, res["log"], res["next"]["date"])
    bet["gap"] = round(bet["chance"] - need, 3)
    bet["chance"], bet["need"] = round(bet["chance"], 3), round(need, 3)
    return bet


def best(stat):
    """The stored lines for one stat, best value first."""
    con = store.connect()
    last = feed.last_fetch(con, stat)
    out = {"stat": stat, "has_key": bool(settings.odds_api_key), "as_of": last and last[0],
           "games": last[1] if last else 0, "credits_left": last and last[2],
           "bets": [], "unrated": []}
    lines = feed.current(con, stat)
    if not lines:
        return out
    # By nickname: the sources differ on "LA" and "Los Angeles", never on "Clippers".
    abbrev = {name.split()[-1]: short for short, name in con.execute("select abbrev, name from teams")}
    people = _candidates(con)
    wanted = {pid for row in lines for pid in people.get(_plain(row[3]), ())}
    rated = projections.project_many(con, sorted(wanted), (stat,))
    for tip, home, away, name, line, over, under in lines:
        teams = {abbrev.get(home.split()[-1]), abbrev.get(away.split()[-1])}
        ids = people.get(_plain(name), [])
        res = next((rated[p] for p in ids if p in rated and rated[p]["next"]
                    and {rated[p]["team"], rated[p]["next"]["opp"]} == teams
                    and rated[p]["next"]["date"] == feed.game_date(tip)), None)
        bet = res and _rate(con, stat, res, tip, line, over, under)
        if bet:
            out["bets"].append(bet)
        else:
            why = "not in the store" if not ids else \
                "too few games" if not any(p in rated for p in ids) else \
                "the store has them on another team or schedule"
            out["unrated"].append({"name": name, "line": line, "why": why})
    out["bets"].sort(key=lambda b: -b["gap"])
    return out


def refresh(stat):
    feed.fetch(store.connect(), stat)
    return best(stat)
