"""The tables of research/injury-rules.md. Usage: python -m research.injury_rules_tables <work folder>"""
import collections
import pickle
import sys
from pathlib import Path

import numpy as np


NIGHTS = ("2026-12-25", "2026-12-26", "2026-12-27")
DRAWS = 10_000


def decided(rows):
    return [r for r in rows if r["result"] in ("won", "lost")]


def american(need):
    return -100 * need / (1 - need) if need >= .5 else 100 * (1 - need) / need


def line(label, rows):
    n, d = collections.Counter(r["result"] for r in rows), decided(rows)
    if not rows:
        return print(f"{label:44}   0")
    rate, need = (np.mean([r["result"] == "won" for r in d]), np.mean([r["need"] for r in d])) if d else (np.nan, np.nan)
    print(f"{label:44}{len(rows):4} {n['won']:4}-{n['lost']}-{n['push']} out {n['sat out']:2} units {sum(r['units'] for r in rows):+6.1f}  won {100 * rate:4.1f}%"
          f"  model {100 * np.mean([r['chance'] for r in d]) if d else np.nan:4.1f}%  needs {100 * need:4.1f}%  price {american(need) if d else 0:+.0f}")


def block(label, rows):
    line(label, rows)
    for night in NIGHTS:
        line("   " + night, [r for r in rows if r["night"] == night])
    for side in ("over", "under"):
        line("   " + side, [r for r in rows if r["side"] == side])


def boot(a, b, what):
    """b's mean less a's, whole games resampled: (difference, low, high, standard error)."""
    events = sorted({r["event"] for r in a + b})
    at = {e: i for i, e in enumerate(events)}
    sums = np.zeros((2, 2, len(events)))
    for k, rows in enumerate((a, b)):
        for r in rows:
            sums[k, 0, at[r["event"]]] += what(r)
            sums[k, 1, at[r["event"]]] += 1
    if not (sums[0, 1].sum() and sums[1, 1].sum()):
        return None
    pick = np.random.default_rng(1).multinomial(len(events), np.ones(len(events)) / len(events), DRAWS).T
    with np.errstate(invalid="ignore", divide="ignore"):
        draws = [(sums[k, 0] @ pick) / (sums[k, 1] @ pick) for k in (0, 1)]
    diff = draws[1] - draws[0]
    diff = diff[np.isfinite(diff)]
    return sums[1, 0].sum() / sums[1, 1].sum() - sums[0, 0].sum() / sums[0, 1].sum(), *np.percentile(diff, [2.5, 97.5]), diff.std()


def compare(label, a, b):
    a, b = decided(a), decided(b)
    for name, what in (("win rate", lambda r: r["result"] == "won"), ("win rate less needed", lambda r: (r["result"] == "won") - r["need"])):
        found = boot(a, b, what)
        if found:
            d, lo, hi, se = (100 * x for x in found)
            same = label.startswith("(")  # two versions of the same picks: a 5 point gap between them isn't in question
            print(f"{label:40} {name:21}{d:+6.1f} points [{lo:+.1f}, {hi:+.1f}]" + ("" if same else f"  could show {2.8 * se:.0f}; nights for 5 points {3 * (2.8 * se / 5) ** 2:.0f}"))


def again(rows):
    return [{**r, **r["again"]} for r in rows if r["class"] == "judged again" and r["again"] and r["again"]["value"]]


def main(folder):
    rows, shown = pickle.load(open(Path(folder) / "rows.pickle", "rb"))
    value = [r for r in rows if r["value"]]
    kept, judged, removed = ([r for r in value if r["class"] == c] for c in ("kept", "judged again", "removed"))
    print("== 1. old-line rule")
    block("all value picks as saved", value)
    block("kept", kept)
    block("removed", removed)
    block("went old, judged again: as saved", judged)
    block("went old, judged again: on the newer line", again(judged))
    line("   of these, the other side now", [r for r in again(judged) if r["side"] != next(v["side"] for v in judged if (v["event"], v["stat"], v["player"]) == (r["event"], r["stat"], r["player"]))])
    gone = [r for r in judged if not r["again"] or not r["again"]["value"]]
    line("   no value on the newer line (as saved)", gone)
    old = removed + judged
    line("every pick that went old (as saved)", old)
    line("   he changed himself", [r for r in old if any(c["pid"] == r["pid"] for c in r["changes"])])
    line("   only teammates changed", [r for r in old if all(c["pid"] != r["pid"] for c in r["changes"])])
    compare("kept less removed", removed, kept)
    compare("kept less all that went old", old, kept)

    print("games behind the removed that were decided:", len({r["event"] for r in decided(removed)}), "; all that went old:", len({r["event"] for r in decided(old)}))
    for label, x, y in (("kept less removed", removed, kept), ("kept less all that went old", old, kept)):
        se = 50 * (1 / len(decided(x)) + 1 / len(decided(y))) ** .5
        print(f"{label}, if every pick were its own coin toss: standard error {se:.1f} points, could show {2.8 * se:.0f}; nights for 5 points {3 * (2.8 * se / 5) ** 2:.0f}")
    expected = [{**r, "result": "won", "need": r["chance"], "as": r["result"]} for r in decided(value)]
    d, lo, hi, _ = boot([{**r, "zero": 0} for r in expected], [{**r, "zero": 1} for r in expected], lambda r: ((r["as"] == "won") - r["need"]) * r["zero"])
    print(f"all value picks: won less the model's expected {100 * d:+.1f} points [{100 * lo:+.1f}, {100 * hi:+.1f}]")

    print("\n== 2. both ways (threes apart)")
    main_ = [r for r in value if r["stat"] != "fg3m"]
    line("threes", [r for r in value if r["stat"] == "fg3m"])
    doubt = [r for r in main_ if r["then"]["ifs"]]
    rest = [r for r in main_ if not r["then"]["ifs"]]
    block("a teammate in doubt", doubt)
    block("nobody in doubt", rest)
    which = collections.defaultdict(list)
    for r in doubt:
        first = r["then"]["ifs"][0]
        ways = first["in"]["value"], first["out"]["value"]  # as "value", which is empty on a line already old
        which[{(True, True): "both", (True, False): "in", (False, True): "out", (False, False): "neither"}[ways]].append(r)
    for key, label in (("both", "value both ways"), ("in", "only if he plays"), ("out", "only if he sits"), ("neither", "neither")):
        block(label, which[key])
        for word, want in (("he played", True), ("he sat", False)):
            line("   " + word, [r for r in which[key] if r["mate_played"] is want])
    compare("nobody in doubt less in doubt", doubt, rest)
    compare("both ways less only if he plays", which["in"], which["both"])

    print("\n== 4. all in")
    line("(a) as saved", value)
    line("(b) same picks under the rule", kept + again(judged))
    line("(c) shown at the start, rule off", shown)
    line("(c) shown at the start, rule on", [r for r in shown if r["value"]])
    line("    the rule took away", [r for r in shown if not r["value"]])
    for label, a, b in (("(b) less (a)", value, kept + again(judged)), ("(c) rule on less off", shown, [r for r in shown if r["value"]])):
        compare(label, a, b)

    print("\n== 5. projections before and after the news")
    lines = [r for r in rows if r["stat"] != "fg3m" and r["class"] != "kept" and r["minutes"] and r["then"] and r["last"]
             and all(c["pid"] != r["pid"] for c in r["changes"])]
    for label, some in (("all saved lines", lines), ("value picks only", [r for r in lines if r["value"]])):
        for stat in (None, "pts", "reb", "ast"):
            x = [r for r in some if stat in (None, r["stat"])]
            before, after, real = (np.array(v, float) for v in zip(*((r["then"]["proj"], r["last"]["proj"], r["actual"]) for r in x)))
            for k, r in enumerate(x):
                r["gain"], r["gain2"] = abs(before[k] - real[k]) - abs(after[k] - real[k]), (before[k] - real[k]) ** 2 - (after[k] - real[k]) ** 2
            out = []
            for key in ("gain", "gain2"):
                events = sorted({r["event"] for r in x})
                s = np.array([[sum(r[key] for r in x if r["event"] == e), sum(r["event"] == e for r in x)] for e in events])
                pick = np.random.default_rng(1).multinomial(len(events), np.ones(len(events)) / len(events), DRAWS)
                d = (pick @ s[:, 0]) / (pick @ s[:, 1])
                out.append(f"{s[:, 0].sum() / s[:, 1].sum():+.3f} [{np.percentile(d, 2.5):+.3f}, {np.percentile(d, 97.5):+.3f}]")
            print(f"{label:18}{stat or 'all three':10}{len(x):4} lines, {len({r['event'] for r in x})} games; moved {np.mean(np.abs(after - before)):.2f}; abs error {np.mean(np.abs(before - real)):.3f} -> "
                  f"{np.mean(np.abs(after - real)):.3f}, better by {out[0]}; squared {np.mean((before - real) ** 2):.2f} -> {np.mean((after - real) ** 2):.2f}, by {out[1]}; "
                  f"leaning {np.mean(real - before):+.2f} -> {np.mean(real - after):+.2f}")


if __name__ == "__main__":
    main(sys.argv[1])
