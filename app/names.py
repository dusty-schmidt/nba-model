"""Matching player names between sources, which write accents and Jr./III differently."""
import collections
import re
import unicodedata

# How a source writes a name -> how the store (NBA.com) has it, both as plain() gives them. ESPN's ids are its own
# and the report has none, so names are all there is. Add one only after checking it is the same man.
ALIASES = {
    "alexandre sarr": "alex sarr",  # the injury report, October 2024
    "carlton carrington": "bub carrington",  # the injury report, October 2024
    "christopher cenac": "chris cenac",  # the injury report
    "hansen yang": "yang hansen",  # the injury report
    "ron holland": "ronald holland",  # DraftKings
}
SUFFIX = re.compile(r" (jr|sr|ii|iii|iv|v)$")


def plain(name):
    """A name without accents, punctuation, case or a suffix like Jr., the way the store has it."""
    letters = (c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    text = re.sub(r"[^a-z ]", "", "".join(letters).lower().replace("-", " "))
    text = SUFFIX.sub("", " ".join(text.split()))
    return ALIASES.get(text, text)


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
