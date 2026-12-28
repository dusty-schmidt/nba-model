# Trimming the model's overconfidence: the method

Written 2026-12-28, before anything below was scored. Results go in a section of their own at the end; this part does not change.

## Why

From December 25 to 27 the model's 528 decided value picks were expected to win about 328 and won 283. The projections stay
entirely ours: they, the spread around them and everything that goes into them never see a betting line. DraftKings' odds come in
only afterwards, for the chance and value that are shown and for choosing value picks.

## The blend

- `raw`: the model's chance of the over on a line, pushes left out, held within 0.5% and 99.5%.
- `book`: DraftKings' chance of the over from both prices of the same line in the same save, its cut taken out in proportion.
- `log-odds(blend) = w * log-odds(raw) + (1 - w) * log-odds(book)`. The under is one minus that.
- **w = 0.25 for every stat.** A judgement from outside projects, which land at about 0.07 to 0.21. It is not fitted, and nothing below
  can change it. 0.10, 0.50 and 1.00 (the model alone), and 0 (DraftKings alone), are reported for information.
- A pick's side is the one whose blended chance beats what its price needs by more. Value is that difference.
- A line with one price has no `book`, so no blend and no blended value. A line older than the injury news is never a value pick.

## The lines

Every graded line since December 23, one per player and stat: the one the model's pick was made on, else the first saved. Lines the
scorecard excludes, pushes and players who sat out are left out. December 25 to 27 use the chance recorded at the time. No chance
was recorded on December 23, so that night is worked out again with only the games before it, and every result is also given without it.

These nights have been looked at before: the raw model's misses and DraftKings' were known when this was written, and so was the
overconfidence. So this is a check that the blend does what it should, not fresh proof. The blend itself has not been scored.

## The rule to ship

All of these, at w = 0.25, over all the lines together:
1. A lower Brier score than the raw model.
2. A lower log loss than the raw model.
3. On the raw model's value picks (3 points or more), the blend's chance of the same side is closer to how often they won.
4. The blend's own picks at value 0 or more win closer to their stated chance than the raw model's value picks did to theirs. With
   fewer than 30 decided, this cannot be tested; that is said, and the first three decide.

95% ranges come from redrawing whole games 10,000 times. DraftKings alone is scored on the same lines, and if the blend
does not beat it, that is said plainly.

## The value cutoff

Count and record at value 0, 1, 2 and 3. The one to recommend is the highest that still leaves 10 or more picks a night on
average on December 25 to 27; if none does, 0, the lowest that covers the price. Ten is a judgement about what makes a useful list. The records are shown but do not choose.

## Results (2026-12-28)

`python -m research.blend` on a copy of the store. 1,183 graded lines in 28 games: 135 on December 23, 237, 311 and 500 on the 25th to
27th. Left out: 32 players who sat out, 16 lines the scorecard excludes, 16 the model did not rate.

| All lines | Brier | minus model | log loss | minus model | minus DraftKings |
|---|---|---|---|---|---|
| model alone | 0.2480 | | 0.6905 | | +0.0133 [+0.0010, +0.0266] |
| **blend, 0.25** | 0.2420 | -0.0061 [-0.0106, -0.0018] | 0.6769 | -0.0136 [-0.0238, -0.0047] | -0.0003 [-0.0031, +0.0028] |
| DraftKings alone | 0.2421 | -0.0059 [-0.0119, -0.0003] | 0.6772 | -0.0133 [-0.0264, -0.0012] | |

1. Brier: **met**. 2. Log loss: **met**. Without December 23 too (-0.0054 [-0.0103, -0.0008] and -0.0122 [-0.0232, -0.0019]).
3. **Met.** The model's 578 value picks won 53.1%. It said 62.1%; the blend says 53.2% of the same bets.
4. **Met.** The blend's 198 picks at value 0 or more won 48.5% and said 53.9%, a miss of 5.4 points; the model's missed by 9.0.

**The blend does not beat DraftKings alone.** They are level. It cures the overconfidence; it is no evidence of an edge. The blend's
picks have not covered their price either: at 0 or more they lost 14.39 units [-35, +8].

By stat, log loss against DraftKings: rebounds -0.0049 [-0.0088, -0.0006], and level for the other three. Rebounds are also the one
stat where the model alone did as well as the blend. Four nights are too few to give a stat its own weight.

### Value cutoff

| Value | Picks | A night, Dec 25-27 | Record | Won | Needed | Units |
|---|---|---|---|---|---|---|
| 0+ | 198 | 60 | 96-102 | 48.5% | 52.4% | -14.39 |
| 1+ | 104 | 32 | 50-54 | 48.1% | 52.3% | -7.35 |
| **2+** | 48 | 14 | 25-23 | 52.1% | 51.7% | +0.87 |
| 3+ | 26 | 8 | 13-13 | 50.0% | 51.8% | -1.00 |

2 is the highest that leaves 10 a night. That it also has the best record is chance. It is about 2 picks a game, so a small night has few.

## What goes by what

- Shown chance, value and picks, and what a bet looks like if a teammate sits: the blend. `raw` on each bet has the model's own.
- One function gives every shown chance, value and cutoff (`service._sides`), and the API sends the cutoff as `value`.
- Which way lines moved is counted for each method on its own, as the two values are on different scales.
- `prop_picks` goes on as before with the model alone, so its record never breaks. `prop_blends` holds the new picks on the same lines.
- "Model + market" goes on with the model's own picks, so its record stays one thing. The same bet on blended picks needs nothing more
  stored, and can be added with a record of its own once there are some. Betting blind takes every line and is not touched.
- Closing saves choose games by the model's own value, as before, so they cost the same: 20, 29 and 45 credits on December 25 to 27.
  By the blend it would have been 14, 22 and 34, with fewer points and threes closing lines, which the weight needs.

## When the weight may move

- Not before **350 finished games** with all four stats, about 7 weeks of normal nights. If the right weight were 0 or 0.50 instead of
  0.25, it takes about 320 to 370 games to show it four times in five; between 0.10 and 0.25, about 900.
- One weight for all stats. It is fitted by log loss on earlier nights only and scored on each next night, against 0.25 on the same lines.
- It moves only if that is better with a 95% range, by whole games, that leaves out zero. A new weight gets a new METHOD.
- A stat gets its own weight only after about 900 games, by the same test against the shared one.
- Lines recorded before the blend went live count, as the raw chance and both prices are kept for them.
