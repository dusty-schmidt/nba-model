"""The NBA's official injury report: a PDF every 15 minutes, which teams must file.

Served openly from the league's file host. (The nba.com page that links to the reports refuses
automated requests, so nothing here asks for it.)
"""
import io
import re
import urllib.error
import urllib.request
from datetime import timedelta
from zoneinfo import ZoneInfo

import pypdf

from app import names

URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{:%Y-%m-%d_%I_%M%p}.pdf"
STATUS = r"Out|Doubtful|Questionable|Probable|Available"


def _get(url):
    with urllib.request.urlopen(url, timeout=10) as reply:
        return reply.read()


def text_of(pdf):
    return " ".join(" ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages).split())


def newest(now):
    """(time, text) of the newest report out by `now`. The latest can be a few minutes late."""
    east = now.astimezone(ZoneInfo("America/New_York"))
    east = east.replace(minute=east.minute // 15 * 15, second=0, microsecond=0)
    for back in range(4):
        at = east - timedelta(minutes=15 * back)
        try:
            return at, text_of(_get(URL.format(at)))
        except urllib.error.HTTPError as error:
            if error.code not in (403, 404):  # how the host says "no such file"
                raise
    raise OSError("no official injury report in the last hour")


def read(text, con):
    """([(team, name, status)], {teams that have filed}), for each team's next game in the report.
    A team without a game in it, or still to file, is not among the filed: nothing is known. A player the
    store doesn't know is given with the last word before the comma as his surname."""
    abbrev = dict(con.execute("select name, abbrev from teams"))
    people = names.players(con)
    marks = re.compile(
        r"(?P<date>\d\d/\d\d/\d{4})|\b(?P<away>[A-Z]{3})@(?P<home>[A-Z]{3})\b"
        r"|(?P<team>" + "|".join(map(re.escape, abbrev)) + r")|(?P<waiting>NOT YET SUBMITTED)")
    day = team = None
    first_day, waiting, found = {}, set(), []
    # "Last, First Status": split at commas, so each piece opens with a first name and status and
    # ends with the next player's last name, after the reason and any new date, game or team.
    text = re.sub(r"(\w) ([^\W\d_a-zA-Z]) (?=\w)", r"\1\2", text)  # "L ó pez"
    pieces = re.sub(r", (Jr|Sr|II|III|IV)\b(\.?),", r" \1\2,", text).split(",")  # "Udeh, Jr., Ernest"
    for n, piece in enumerate(pieces):
        if n:
            player = re.match(r" ?(\S+(?: \S+){0,2}?) (" + STATUS + r")\b", piece)
            if player and (day, team) == (first_day.get(team), team):
                words = pieces[n - 1].split()[-4:]
                for k in range(len(words)):  # the longest run of words that is someone's name
                    name = f"{player[1]} {' '.join(words[k:])}"
                    if words[k][0].isalpha() and names.plain(name) in people:
                        found.append((team, name, player[2]))
                        break
                else:
                    last = words[-2:] if names.SUFFIX.search(f" {words[-1].lower().strip('.')}") else words[-1:]
                    found.append((team, f"{player[1]} {' '.join(last)}", player[2]))
        for mark in marks.finditer(piece):
            if mark["date"]:
                month, date, year = mark["date"].split("/")
                day = f"{year}-{month}-{date}"
            elif mark["home"]:
                first_day.setdefault(mark["home"], day)
                first_day.setdefault(mark["away"], day)
            elif mark["team"]:
                team = abbrev[mark["team"]]
            elif mark["waiting"] and first_day.get(team) == day:
                waiting.add(team)
    return found, set(first_day) - waiting
