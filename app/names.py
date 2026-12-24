"""Matching player names between sources, which write accents and Jr./III differently."""
import collections
import re
import unicodedata

SUFFIX = re.compile(r" (jr|sr|ii|iii|iv|v)$")


def plain(name):
    """A name without accents, punctuation, case or a suffix like Jr."""
    letters = (c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    text = re.sub(r"[^a-z ]", "", "".join(letters).lower().replace("-", " "))
    return SUFFIX.sub("", " ".join(text.split()))


def players(con):
    """{plain name: [player ids]} for everyone who has played."""
    out = collections.defaultdict(list)
    for pid, name in con.execute(
            "select espn_id, name from players where espn_id in "
            "(select espn_id from game_logs where source='official' and minutes > 0)"):
        out[plain(name)].append(pid)
    return out


def teams(con):
    """{nickname: abbreviation}. Sources differ on "LA" and "Los Angeles", never on "Clippers"."""
    return {name.split()[-1]: short for short, name in con.execute("select abbrev, name from teams")}
