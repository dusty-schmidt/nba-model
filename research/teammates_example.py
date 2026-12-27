"""What the live projection does when one named teammate is out, by calling the service's own code.

The injury list is made up here, so ESPN is never asked and nothing is stored.
Usage: DATA_DIR=<a copy> python -m research.teammates_example <team> [player id out]...
"""
import sys

from app import store
from app.injuries import service as injuries
from app.projections import absences, service
from research import teammates


def ask(con, pids, team, out):
    """The live projections for the next game if exactly these players are on the list."""
    injuries.current = lambda _: {"as_of": "made up", "source": "made up", "teams": {team},
                                  "status": {p: "Out" for p in out}}
    return service.project_many(con, pids)


def main(team, out):
    con = store.connect()
    gone = absences.Absences(con)
    names = dict(con.execute("select espn_id, name from players"))
    squad = sorted(((gone.usual(p), p) for p, ago in gone._last[team].items()
                    if ago <= absences.RECENT and gone.usual(p) is not None and gone.team(p) == team),
                   key=lambda x: -x[0][0])
    print("last 20 games: minutes, points, rebounds, assists")
    for usual, p in squad:
        print(f"  {p:8} {names[p]:26} " + " ".join(f"{v:5.1f}" for v in usual))
    pids = [p for _, p in squad if gone.usual(p)[0] >= 10]
    healthy = ask(con, pids, team, [])
    print("\nnobody listed: projection (out_shift the page shows)")
    show(pids, healthy, names)
    for absent in out:
        print(f"\n{names[absent]} listed out: projection, change from nobody out (out_shift the page shows)")
        now = ask(con, [p for p in pids if p != absent], team, [absent])
        print("  counted as out:", next(iter(now.values()))["out"])
        show([p for p in pids if p != absent], now, names, healthy)
        shares(con, team, squad, absent, names)


def shares(con, team, squad, absent, names, night="9998-12-31"):
    """The minutes the tested methods C and D would hand out, last 10 games, likeness 2.0 (teammates.md)."""
    lg = teammates.League(con)
    level = lg.month("2100-01")
    lg.month = lambda _: level
    here = [p for _, p in squad if p != absent]
    lg.here[team][night] = set(here)
    lg.team_days[team].append(night)
    for p in here:
        lg.days[p].append(night)
        lg.teams[p].append(team)
    print(f"  minutes handed out (C: by minutes; D: by minutes and role), {names[absent]} is a {lg.kind(absent, night)}")
    for p in here:
        n = len(lg.days[p]) - 1
        if n < service.MIN_PRIOR or lg.usual(p, night)[0] < teammates.POOL_FROM:
            continue
        out_ = teammates.figures(lg, p, n, 10, (None, 2.0))
        lg.here[team][night].add(absent)
        lg._night.clear()
        in_ = teammates.figures(lg, p, n, 10, (None, 2.0))
        lg.here[team][night].discard(absent)
        lg._night.clear()
        c, d = (out_[0][t] - in_[0][t] for t in (None, 2.0))
        print(f"    {names[p]:26} {lg.kind(p, night):6} usual {lg.usual(p, night)[0]:4.1f}  C {c:+.1f}  D {d:+.1f}")


def show(pids, found, names, before=None):
    for p in pids:
        cells = []
        for stat, d in found[p]["stats"].items():
            change = f" {d['proj'] - before[p]['stats'][stat]['proj']:+.2f}" if before else ""
            cells.append(f"{stat} {d['proj']:5.2f}{change} ({d['out_shift']:+.2f})")
        print(f"  {names[p]:26} " + " | ".join(cells))


if __name__ == "__main__":
    main(sys.argv[1], [int(x) for x in sys.argv[2:]])
