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

## Results (2026-12-28): nothing passes, nothing ships

`python -m research.ranges` on a copy of the store: 28,603 player games (20,358 in 2025-26, 8,245 in 2026-27). The shipped version
gives the scores `README.md` has for 2025-26 exactly. K: 80 for points, rebounds and assists, 320 for threes. Gain in Brier over
shipped, plus is better, * the 95% interval excludes zero (2025-26 / 2026-27; resampling players, both seasons):

| stat | player | minutes | both |
|---|---|---|---|
| pts | +0.00007 / -0.00001; +0.00004 | 0 / +0.00003; +0.00001 | +0.00005 / 0; +0.00004 |
| reb | +0.00007 / +0.00024*; +0.00012* | -0.00001 / +0.00002; 0 | +0.00004 / +0.00020*; +0.00009 |
| ast | -0.00012* / -0.00003; -0.00009* | -0.00002 / +0.00009*; +0.00001 | -0.00011 / +0.00005; -0.00006 |
| fg3m | -0.00008* / -0.00013*; -0.00009* | +0.00001 / +0.00006*; +0.00003* | -0.00006 / -0.00008; -0.00006 |

- **Nearest to passing:** rebounds with his own range (this season only, and no better than `level` over both) and threes with
  unsteady minutes (this season only, and worth 0.02%). With twelve tests, some would look good by luck.
- **Players do differ, by less than it seems.** For points, the fifth called steadiest missed by 5.4 where the shipped range says 6.0; the
  swingiest by 7.0 where it says 6.7. In about 80% of games his own range is within roughly 10% of the `level` one.
- **His own range does describe points and rebounds better as a whole.** The log score improves for rebounds in both seasons (+0.0055* / +0.0047*) and
  for points (+0.0016* / +0.0019). The steadiest fifth's points landed in his own middle range 82% of the time (84% intended; the shipped
  range held 86%), the swingiest's 82% (83% intended; shipped 79%). That is not seen in the chances at lines near his average: his own
  range moves those by 0.5 to 0.9 points of chance on average.
- **It lasts a little.** Misses against expected, 2025-26 with 2026-27 (219 players): correlation 0.23 points, 0.20 rebounds, 0.16
  threes, 0.07 assists. For assists and threes a player's own swing is mostly noise, and using it makes the chances worse.
- **Lines far from the projection** are no exception: past one range away nothing helped but a trace (+0.00002) on points with minutes.
- No sportsbook lines were scored. This is about how accurate the chances are, not whether they beat DraftKings.

If a feature ever needs the whole range (a floor and ceiling, or fantasy points), `player` for points and rebounds is the version to test again.
