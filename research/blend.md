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
