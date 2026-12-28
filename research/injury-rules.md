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
