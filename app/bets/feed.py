"""DraftKings' player lines from The Odds API (https://the-odds-api.com/liveapi/guides/v4/).

Listing games is free; each game's lines for one stat cost one credit, once there are any. Every fetch is kept in
prop_lines, so the model can later be scored against real lines.

Up to 10 books cost the same as one (the guide above, under regions and bookmakers), so a pull that is paid for
anyway also saves other books' lines, in prop_books. Nothing on the pages, no pick and no score reads those yet.
A stat is charged once ANY book asked for has it, so the others are asked for only when DraftKings already had
every stat of that pull: never by the watcher's free looks for first lines. prop_book_pulls keeps what each such
pull was charged. One charged more than a credit a stat turns them off by itself, and until one pull is known to
have cost no more, they are asked for on one game at a time (_with_others).
"""
import http.client
import json
import sqlite3
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import settings

BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"
MARKETS = {"pts": "player_points", "reb": "player_rebounds", "ast": "player_assists",
           "fg3m": "player_threes"}
BOOK = "draftkings"
# Nine more, all on the free plan. More than 10 in all would cost double.
OTHERS = ("fanduel", "betmgm", "betrivers", "espnbet", "hardrockbet", "bovada", "betonlineag", "betparx", "pinnacle")
TRIAL = timedelta(hours=1)  # how long a pull whose charge never became known holds off the next try
AGAIN_AFTER = timedelta(minutes=1)  # the source updates once a minute; also absorbs double taps

_lock = threading.Lock()
_done = {}  # night -> when its lines were last fetched


class FeedError(Exception):
    """The lines could not be fetched. The message is for the page and never holds the key."""


class Refused(FeedError):
    """The Odds API would not take the request as it was asked. Nothing is charged."""


def now():
    return datetime.now(timezone.utc)


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def game_date(commence):
    """The Eastern date of a tip-off, as the schedule writes it."""
    tip = datetime.fromisoformat(commence.replace("Z", "+00:00"))
    return tip.astimezone(ZoneInfo("America/New_York")).date().isoformat()


def _get(path, bill=None, **params):
    """(the answer, credits left). What the request cost is put in `bill`, if given."""
    query = urllib.parse.urlencode({"apiKey": settings.odds_api_key, **params})
    try:
        with urllib.request.urlopen(f"{BASE}{path}?{query}", timeout=20) as reply:
            if bill is not None:
                bill["charged"] = _credits(reply.headers.get("x-requests-last"))
            return json.load(reply), reply.headers.get("x-requests-remaining")
    except urllib.error.HTTPError as error:
        body = error.read().decode(errors="replace")
        if "OUT_OF_USAGE_CREDITS" in body:
            why = "this month's odds credits are used up"
        elif error.code == 401:
            why = "The Odds API did not accept the key"
        else:
            why = f"The Odds API answered {error.code}"
            if error.code in (400, 422):
                raise Refused(why) from None
        raise FeedError(why) from None
    except (OSError, ValueError, http.client.HTTPException):
        raise FeedError("The Odds API could not be reached") from None


def events(con):
    """(games still to start, credits left), which is free to ask. The list is kept for nights()."""
    found, left = _get("/events")
    with con:
        con.execute("delete from prop_events")
        con.executemany("insert into prop_events values (?,?,?,?)", [
            (e["id"], e["commence_time"], e["home_team"], e["away_team"]) for e in found])
        con.executemany("insert or replace into prop_starts values (?,?,?)", [
            (e["id"], e["commence_time"], stamp(now())) for e in found])
    return [e for e in found if e["commence_time"] > stamp(now())], _credits(left)


def _credits(left):
    return None if left is None else int(float(left))


def nights(con):
    """The Eastern dates with games still to start, soonest first."""
    return sorted({game_date(c) for (c,) in con.execute(
        "select commence from prop_events where commence > ?", (stamp(now()),))})


def cost(con, night):
    """The most credits every stat can cost for the night's games still to start."""
    return len(MARKETS) * sum(game_date(c) == night for (c,) in con.execute(
        "select commence from prop_events where commence > ?", (stamp(now()),)))


def held():
    """The files of paid lines that are not in the store yet."""
    return sorted((settings.data_dir / "unsaved").glob("*.json"))


def _hold(paid):
    """Keep paid lines in a file until the store has them."""
    path = settings.data_dir / "unsaved" / f"{paid['fetched'].replace(':', '')}-{paid['event']}-{(paid['stats'] or ['books'])[0]}.json"
    path.parent.mkdir(exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(paid))
    part.replace(path)
    return path


def _store(con, path):
    """Put one held file's lines into the store, all or nothing and only once, then drop the file. DraftKings' lines
    go first and by themselves, so that nothing about the other books can lose them."""
    paid = json.loads(path.read_text())
    event, fetched, stats, books = paid["event"], paid["fetched"], paid["stats"], paid.get("books")
    with con:
        con.execute("begin immediate")
        if books:
            con.execute("insert into prop_book_pulls values (?,?,?,?) on conflict do update set charged=excluded.charged",
                        (event, fetched, books["asked"], books["charged"]))
        if stats and not con.execute("select 1 from prop_lines where event_id=? and fetched_at=? and stat=?",
                                     (event, fetched, stats[0])).fetchone():
            con.executemany("insert into prop_lines values (?,?,?,?,?,?,?,?,?,?)", paid["lines"])
            if paid["kind"]:
                _record(con, fetched, stats, 1, paid["left"], paid["night"], paid["kind"])
            if paid["kind"] == "closing":
                con.executemany("update prop_closing set closed_at=?, paid=1 where event_id=? and stat=?",
                                [(fetched, event, stat) for stat in stats])
    if books and books["lines"]:
        try:
            with con:
                con.execute("begin immediate")
                if not con.execute("select 1 from prop_books where event_id=? and fetched_at=?",
                                   (event, fetched)).fetchone():
                    con.executemany("insert into prop_books values (?,?,?,?,?,?,?,?,?)", books["lines"])
        except sqlite3.OperationalError as error:  # locked: the file stays, and the next run stores the rest
            print(f"the other books' lines wait for the next run: {error}", file=sys.stderr, flush=True)
            return
    path.unlink(missing_ok=True)


def _store_or_set_aside(con, path):
    """Store a held file. One that can never be stored is renamed to .bad, so that it does not stop later saves.
    Returns whether it was stored."""
    try:
        _store(con, path)
    except sqlite3.OperationalError:  # locked: worth another try
        raise
    except (sqlite3.Error, ValueError, KeyError, TypeError) as error:
        from app import jobs  # which imports this module
        path.replace(path.with_suffix(".bad"))
        jobs.failed(f"paid lines could not be stored and are set aside in {path.stem}.bad: {error!r}")
        return False
    return True


def store_held(con):
    """Store what an earlier run paid for but could not save. Returns how many games that was."""
    stored = 0
    for path in held():
        try:
            if not _store_or_set_aside(con, path):
                continue
        except FileNotFoundError:  # another job was faster
            continue
        print(f"stored lines paid for earlier: {path.stem}", flush=True)
        stored += 1
    return stored


def _with_others(con, event, stats, fetched):
    """Whether to ask for the other books as well: only where that cannot cost more than DraftKings alone. Until a
    pull is known to have cost no more, only one may try: it is written down before asking, in one step, so that
    several games or jobs at once cannot all try."""
    if not settings.more_books:
        return False
    known = {stat for (stat,) in con.execute("select distinct stat from prop_lines where event_id=?", (event,))}
    if not known.issuperset(stats):
        return False
    try:
        with con:
            con.execute("begin immediate")
            if con.execute("select 1 from prop_book_pulls where charged > asked").fetchone():
                return False
            if con.execute("select 1 from prop_book_pulls where charged <= asked and charged > 0").fetchone():
                return True
            if con.execute("select 1 from prop_book_pulls where charged is null and fetched_at > ?",
                           (stamp(now() - TRIAL),)).fetchone():
                return False
            con.execute("insert or replace into prop_book_pulls values (?,?,?,null)", (event, fetched, len(stats)))
            return True
    except sqlite3.OperationalError:  # locked: DraftKings alone, as before
        return False


def _read(book, stats):
    """{(stat, player, line): {"Over": price, "Under": price}} of one book, and {stat: when it last changed}.
    An entry that is not a whole line is left out: the pull is paid for, so the rest must be kept."""
    lines, changed = {}, {}
    for market in book.get("markets") or ():
        stat = next((s for s in stats if MARKETS[s] == market.get("key")), None)
        for o in (market.get("outcomes") or ()) if stat else ():
            name, side, line, price = (o.get(k) for k in ("description", "name", "point", "price"))
            if not (isinstance(name, str) and side in ("Over", "Under") and isinstance(line, (int, float))
                    and isinstance(price, (int, float))):
                continue
            lines.setdefault((stat, name, line), {})[side] = price
            changed[stat] = market.get("last_update")
    return lines, changed


def _save_game(con, e, stats, fetched, kind=None):
    """Fetch and store one game's lines in one request: (stats DraftKings had, credits left). With a kind, the
    fetch is written down with them."""
    def ask(books, bill):
        return _get(f"/events/{e['id']}/odds", bill=bill, bookmakers=",".join(books),
                    markets=",".join(MARKETS[s] for s in stats), oddsFormat="american")

    bill, others = {}, _with_others(con, e["id"], stats, fetched)
    try:
        found, left = ask((BOOK, *OTHERS) if others else (BOOK,), bill)
    except Refused:
        if not others:
            raise
        others = False  # perhaps a book was renamed: DraftKings' lines matter more
        print("the other books were refused, so only DraftKings was asked for", flush=True)
        found, left = ask((BOOK,), bill)
    read = {book.get("key"): _read(book, stats) for book in found.get("bookmakers", [])}
    read.pop(None, None)
    lines, left = read.pop(BOOK, ({}, {}))[0], _credits(left)
    had = {stat for stat, _, _ in lines}
    paid = {
        "event": e["id"], "fetched": fetched, "night": game_date(e["commence_time"]), "kind": kind,
        "left": left, "stats": sorted(had), "lines": [
            (fetched, stat, e["id"], e["commence_time"], e["home_team"], e["away_team"],
             name, line, prices.get("Over"), prices.get("Under"))
            for (stat, name, line), prices in lines.items()]}
    if others:
        paid["books"] = {"asked": len(stats), "charged": bill.get("charged"), "lines": [
            (fetched, book, stat, e["id"], name, line, prices.get("Over"), prices.get("Under"), changed[stat])
            for book, (theirs, changed) in read.items() for (stat, name, line), prices in theirs.items()]}
        print(f"{len(read)} other books too: {len(stats)} stats asked for, {bill.get('charged')} credits charged",
              flush=True)
    if had or others:  # paid for, so kept even if the store is locked or the next game's request fails
        _store_or_set_aside(con, _hold(paid))
    return had, left


def _record(con, fetched, stats, games, left, night, kind):
    con.executemany("insert into prop_fetches (fetched_at, stat, games, credits_left, night, kind) "
                    "values (?,?,?,?,?,?)", [(fetched, stat, games, left, night, kind) for stat in stats])


def save(con, game, stats, kind):
    """Fetch and store one game's lines. Costs one credit for each stat that has lines; asking for
    lines that are not up yet is free. Returns (the stats DraftKings had, credits left or None if not told)."""
    return _save_game(con, game, stats, stamp(now()), kind)


def _last_full(con, stat, night):
    """When the whole night was last fetched for this stat, or ""."""
    return con.execute("select coalesce(max(fetched_at), '') from prop_fetches "
                       "where stat=? and night=? and kind='all'", (stat, night)).fetchone()[0]


def fetch(con, night=None):
    """Store every stat's lines for one night, by default the next with games still to start.
    Returns (credits spent, or None if not told; what is missing, in words). One game failing does
    not stop the others. Raises, with nothing spent, if there are too few credits for all of it."""
    asked = now()
    with _lock:  # a second tap or tab waits here, then finds it done
        known = night or next(iter(nights(con)), None)
        if known in _done and _done[known] > asked - AGAIN_AFTER:
            return 0, ["Player lines were updated less than a minute ago, so nothing was spent"]
        store_held(con)
        listed, before = events(con)
        night = night or next(iter(nights(con)), None)
        games = [e for e in listed if game_date(e["commence_time"]) == night]
        if not games:
            return 0, ["No games left to start, so there are no player lines to get"]
        need = len(games) * len(MARKETS)
        if before is not None and before < need:
            raise FeedError(f"Player lines need up to {need} credits and {before} are left, "
                            "so nothing was spent")
        fetched, had, left, failed, row = stamp(now()), {}, before, {}, 0
        for e in games:
            if row == 2:  # the service is down or refusing: don't wait on every game
                failed[e["id"]] = "not asked"
                continue
            try:
                stats, after = _save_game(con, e, MARKETS, fetched)
            except FeedError as error:
                failed[e["id"]], row = str(error), row + 1
            else:
                had[e["id"]], left, row = stats, left if after is None else after, 0
        if len(failed) == len(games):
            raise FeedError(failed[games[0]["id"]])
        # Only a look at every game may hide older lines as taken down (see current).
        with con:
            _record(con, fetched, set().union(*had.values()) if failed else MARKETS, len(games), left, night,
                    "part" if failed else "all")
        _done[night] = now()
        title = {e["id"]: f"{e['away_team']} @ {e['home_team']}" for e in games}
        missing = [f"No new player lines for {title[e]}: {why}" for e, why in failed.items()]
        for stat, market in MARKETS.items():
            without = [title[e] for e, stats in had.items() if stat not in stats]
            if without:
                where = "" if len(without) == len(games) else " for " + ", ".join(without)
                missing.append(f"No {market.split('_')[1]} lines are up{where}")
        return None if before is None else before - left, missing


def credits_left(con):
    row = con.execute("select credits_left from prop_fetches where credits_left is not null "
                      "order by fetched_at desc, rowid desc limit 1").fetchone()
    return row and row[0]


def current(con, stat, night):
    """(when the night was last looked at, its newest lines for games that have not started):
    (event, seen, commence, home, away, player, line, over price, under price)."""
    full = _last_full(con, stat, night)
    rows = [r for r in con.execute(
        "select p.event_id, p.fetched_at, coalesce(e.commence, p.commence) tip, p.home, p.away, "
        "p.player, p.line, p.over_price, p.under_price from prop_lines p join "
        "(select event_id, max(fetched_at) newest from prop_lines where stat=:s group by 1) n "
        "on n.event_id = p.event_id and n.newest = p.fetched_at "
        "left join prop_events e on e.event_id = p.event_id "
        # Older than the last look at the whole night: the book has taken them down since.
        "where p.stat=:s and p.fetched_at >= :full and tip > :now",
        {"s": stat, "full": full, "now": stamp(now())}) if game_date(r[2]) == night]
    return max([full] + [r[1] for r in rows]) or None, rows


def first_lines(con, stat, event_ids):
    """{(event, player): (seen, line, over price, under price)} as first saved."""
    out = {}
    for event in event_ids:
        for player, *line in con.execute(
                "select player, fetched_at, line, over_price, under_price from prop_lines "
                "where stat=? and event_id=? order by fetched_at, rowid", (stat, event)):
            out.setdefault((event, player), tuple(line))
    return out
