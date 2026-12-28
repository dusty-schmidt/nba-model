# Did the injury rules help on December 25 to 27? (groups written 2026-12-28, before any result on them)

Data: a copy of the live store of December 28, 12:19 AM ET. All 25 games of the three nights (5, 8, 12) are finished and graded, none held. Picks: every saved value pick (gap of 0.03 or more)
on a game of those nights, without the 16 of Blazers at Wizards that the scorecard excludes. Script: `python -m research.injury_rules <copy>`.

**Replay.** The live code (main at ca700c1) is run at a past moment: injury lists and lines saved later are hidden, and the night's own and later games are removed before the models are fitted, once for each night.
The newest list saved by then is used whatever its age, because the live app would have asked for one. The saved picks were made by the versions live at the time, so their chances can differ from the replay's; the table says by how much.

1. **Old-line rule**, each saved value pick in one class, by the app's own `History` on the lists up to the scheduled start:
   - *kept*: its line is not old at the start (a change that was undone is not one);
   - *judged again*: its line is old at the start, but a later saved line isn't. The first such line is judged a minute after it was saved: is it value, on which side, and how did it end at that line and price;
   - *removed*: its line is old and no later one is free of the news.
2. **Both ways**: the live `ifs` a minute after the pick's line was saved (or when the pick was recorded, if known). *In doubt*: at least one entry. By the first entry, the one that moves the pick most: value both ways, only if he plays,
   only if he sits, neither (the replay gives no value at all); and by whether he played. Threes have no entries by design and are shown apart, not among the rest.
3. **For each group**: picks, won, lost, push, sat out, units at one unit a bet, win rate, the model's expected and the price's needed win rate, average price. By night, and by over and under.
4. **All in**: (a) the original value picks as saved; (b) the same picks under the rule: kept, plus those judged again that are still value, at the newer line and price; (c) every line shown as value one second before the scheduled start by the live
   code, with the rule and with the rule switched off. The two in (c) differ by the rule alone; (a) and (c) also differ by which line and price is taken.
5. **Projections**, for saved lines (value or not) where a 15+ minute teammate, and not the player himself, changed between counted as playing and counted as out between the save and the start, net, and the player played: absolute and squared error of the
   replayed projection when saved against the one at the start. Threes left out: their model counts no teammates.
6. **Uncertainty**: games resampled 10,000 times, whole games at a time. Differences in win rate, and in win rate less what the price needs. Smallest difference three nights can show: 2.8 standard errors (80% chance, 5% two-sided).
   Nights needed for 5 points: three times the square of that over 5.

# Results (2026-12-28)

All tables: `injury_rules_tables.txt` (`python -m research.injury_rules_tables <work folder>` after the replay). The replay gives the saved picks back: same side on all 544, median difference in chance 0.000, mean 0.005.

**In short.** Three nights can't say whether the old-line rule or the both-ways split picks winners; nothing in them says that they do. Projections were closer to the result after the news than before it, unproven on three nights.
Over two seasons of injury reports, counting listed absences beat ignoring them. Separately, the picks won far less often than the model expected.

| value picks | picks | won-lost | sat out | units | won | model expected | price needed |
|---|---|---|---|---|---|---|---|
| all, as saved | 544 | 283-245 | 16 | +1.0 | 53.6% | 62.2% | 53.5% |
| kept | 361 | 192-169 | 0 | -2.8 | 53.2% | 62.3% | 53.6% |
| went old, all | 183 | 91-76 | 16 | +3.8 | 54.5% | 62.0% | 53.2% |
| went old, never a newer line (removed) | 50 | 19-15 | 16 | +1.2 | 55.9% | 60.8% | 53.9% |
| went old, newer line, as first saved | 133 | 72-61 | 0 | +2.7 | 54.1% | 62.4% | 53.1% |
| of those, still value: on the newer line | 90 | 46-44 | 0 | -3.0 | 51.1% | 62.9% | 53.3% |
| the same picks under the rule (kept and still value) | 451 | 238-213 | 0 | -5.8 | 52.8% | 62.4% | 53.5% |
| teammate in doubt | 131 | 68-55 | 8 | +4.8 | 55.3% | 63.4% | 53.1% |
| nobody in doubt | 333 | 171-156 | 6 | -9.0 | 52.3% | 62.1% | 53.6% |
| value both ways | 90 | 48-37 | 5 | +5.5 | 56.5% | 65.3% | 53.1% |
| only if he plays | 37 | 18-17 | 2 | -1.3 | 51.4% | 59.0% | 53.0% |

- **Kept less removed:** -2.7 points of win rate. Only 34 removed picks were decided, in 7 games, too few to resample: that interval [-12.2, +8.1] is too narrow. Taking every pick as its own coin toss, the least error there can be, it is
  about [-20, +15]: three nights could show 25 points, and 5 points would take about 76 nights.
- **Kept less went old:** -1.3 points of win rate [-16.3, +11.9]. Three nights could show a gap of about 20 points; 5 points would take about 48 nights like these. Nobody less somebody in doubt: -3.0 [-16.9, +10.6], about 45 nights.
  Both ways less only if he plays: +5.0 [-17.1, +27.0], about 118 nights. 
- **All in:** the same picks went from +1.0 units as saved to -5.8 under the rule, -0.8 points of win rate [-2.7, +0.9]: noise. For someone who had bet before the news this isn't the rule on or off, since those bets stand either way. The rule's direct effect is on
  what the app shows just before the start: it took away 34 lines, which went 18-16 for -2.1 units.
- **What the rule did for certain:** all 16 picks on players who then sat were among the removed. Such bets are returned, so this saves no units.
- **Only if he sits** can't happen on a saved pick here: every one of these teammates was Day-To-Day, counted as playing.
- **Projections:** 246 saved lines in 16 games had a teammate change. Average error 2.650 before the news, 2.602 after: better by 0.048 [-0.044, +0.161]; squared error 14.92 to 14.20, better by 0.72 [-0.31, +1.82]. Assists alone are clear of zero (+0.071 [+0.026, +0.127]), one of eight looks.
- **Two seasons** (`teammates.md` on branch `teammate-out-test`: the league's report an hour before the start, 28,390 player-games of 15+ minute players): the live way of counting absences against ignoring them. Brier gain for points +0.00149 [+0.00075, +0.00225] in 2025-26 and
  +0.00154 [+0.00054, +0.00251] in 2026-27; assists +0.00110 [+0.00053, +0.00171] and +0.00158 [+0.00072, +0.00247]; rebounds +0.00058 and +0.00055, neither clear of zero. Average error is clearly lower for all three in both seasons (points
  by 0.065 and 0.077, 1.3% and 1.6%). Threes have no adjustment. With a 28+ minute
  teammate listed out the points gain is about twice as large, +0.00301 [+0.00148, +0.00459] and +0.00267 [+0.00082, +0.00460], while average error hardly moves (0.006 and 0.021, neither clear). Not a clean holdout: both seasons were looked at in earlier work; the league's report, not ESPN's
  list; lines around each player's own average, not a sportsbook's. No old sportsbook lines are saved, so this can't test the old-line rule.
- **The picks won less than the model expected:** 53.6% against 62.2%, -8.6 points [-13.2, -4.0], over all 528 decided. The columns were fixed beforehand, and it is clear of zero even on three nights. They won what the prices needed (53.5%), no more.
- **Found after looking, so only a thing to watch:** what the app showed as value a second before each start went 236-246, -39.7 units, and 218-230, -37.6, with the rule. Picks that were still value then had gone 209-201 as saved; those that no longer were, 74-44.
- **The earlier count** (178 touched, 53-39; 355 untouched, 133-104) was made at 8:28 PM on December 27, with 196 picks unfinished. The same script on the full data gives 191 touched at some point, of which 8 changes were undone by the start: 183, 91-76, exactly
  this replay's. The total grew from 533 to 544 because 11 more value picks were saved that evening.

**Corrected before it was reported:** seven of the 16 excluded Blazers at Wizards picks had slipped into (c), which read 238-251 and 218-234 at first.

**Weak points.** Three nights and 25 games; many cuts of the same picks. The lists are ESPN's as saved, every 10 to 60 minutes. The picks were made by the versions live then, the rest is judged by today's.
