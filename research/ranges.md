# A range for each player: the method

Written 2026-12-28, before anything below was scored. Results go in a section of their own at the end; this part does not change.

## Why

The card's range (its `sd`) depends on the stat and the size of the projection, and on nothing about the player
(`service.spread`). Two players projected for 15 points get the same range, even if one is steady and the other swings.
The first build did use a player's own misses, but without the size of the projection; that pairing has not been tested.
The projections do not change here, only the range around them.

## Versions

Each multiplies the shipped variance by a factor, from strictly earlier games. Only games of players averaging 15 or more minutes
are used and scored. The result still cannot go below what the shipped card allows (1.02 x the projection).

- `level` (a control, cannot ship): one factor for the whole stat, what past misses came to against what was expected.
- `player`: his own past misses against what was expected, pulled toward his archetype's:
  (sum of misses squared + K x v x archetype's factor) / (sum of expected variance + K x v), where v is this game's shipped variance.
- `minutes`: a factor that grows with how unsteady his minutes are (their spread over his last 20 games, divided by their average).
  A straight line in its log through ten equal bins of earlier games.
- `both`: `minutes` first, then `player` on what that leaves.

Past misses are the ones the service measures for its range: projections by a model that has not seen that player. Within the
month being scored they are the walk-forward projections of his earlier games that month. K comes from (5, 10, 20, 40, 80, 160,
320, 640), the best log score from December 2024 to April 2025, and is then frozen. Archetypes were fitted on 2025-26, so for
that season the pull toward them has seen the season's averages.

## The rule to ship

Walk-forward by month, the games and three lines of `projections.py`; points, rebounds and assists knowing who is out, threes without.
For each stat, a version passes only if all of these hold:
1. Brier better than shipped in 2025-26 and in 2026-27, each with a 95% interval (resampling dates) above zero.
2. Over both seasons, better than `level`, with an interval above zero.
3. Over both seasons, better than shipped with an interval above zero when whole players are resampled instead of dates.

If both single versions pass, the one with the larger gain over both seasons ships. `both` ships only if it passes and also beats
each single version over both seasons with an interval above zero. Twelve tests are being made, which is said with the results.

## Reported to explain, not to decide

The three lines sit near the average, where the range matters least. So also: the log score of the exact result, Brier by how far the line is
from the projection, how often the 1.02 floor holds, how often results land inside the middle 80% for the steadiest and swingiest
fifths of players, and whether a player who swings in one season swings in the next.
