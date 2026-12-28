"""The chance a bet is shown and picked by: the model's own mixed with DraftKings', in log-odds.

The model alone is too sure of itself (research/blend.md). Its projections never see a line: this is applied to its
finished chance, with DraftKings' chance from the two prices of the same line in the same save.
"""
import math

WEIGHT = 0.25  # the model's share; set in advance, not fitted: research/blend.md says when it may move
VALUE = 0.02  # the least blended value of a pick
METHOD = "log-odds 1"  # kept with every pick: change it with anything here that changes a chance
EDGE = 0.005


def _log_odds(p):
    p = min(max(p, EDGE), 1 - EDGE)
    return math.log(p / (1 - p))


def mix(chance, book, weight=WEIGHT):
    """Both chances are of the same side."""
    return 1 / (1 + math.exp(-(weight * _log_odds(chance) + (1 - weight) * _log_odds(book))))


def fair(need, other):
    """DraftKings' chance of a side without its cut, from what that side's price and the other's need to break even."""
    return need / (need + other)
