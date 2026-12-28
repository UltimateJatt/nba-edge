# Stage 2b brief: learned model plus market consensus

Review of stage 2: the testing method was sound, but the hand-set minutes and teammate coefficients were weak, and the model alone was badly overconfident at posted lines (60%+ picks hit about 54%). Reviewer prototypes in `data/prototype/cons.py` and `gbm.py` (read them; they are rough) showed, on 2025-26 only:

| | Result |
|---|---|
| Minutes error, all / when teammates averaging 30+ minutes are newly out | 5.16 to 4.75 / 5.82 to 5.09 |
| Points error | 4.585 to 4.486 |
| Average no-vig chance of the other books, at 60%+ | predicted 62.2%, hit 64.1% (n=2,437) |
| Consensus + learned model, at 60%+ | predicted 62.6%, hit 64.5% (n=2,674) |
| Log loss on 46,271 props | consensus 0.68843, blend 0.68770 (90% interval of gain 0.00043 to 0.00105) |
| FanDuel opening price, blend EV >= 0 | +3.0% return, 90% interval +0.4% to +5.4%, n=5,716 |
| Same, and chance >= 60% | only 209 picks, +3.0%, interval -7% to +12% |

These are exploratory numbers. Reproduce them independently; if you cannot, say so and find out why.

## Build
1. **Learned layer** replaces the hand-set minutes, teammate and ridge layers (delete what is no longer used). Gradient boosted correction on the existing best baseline, refit monthly on earlier data only. Key features: each player's average minutes over his team's previous 10 games counting absences as zero; minutes, points, rebounds and assists newly vacated by Out and Doubtful teammates, in total and same role; minutes being taken back by returning players; rest; starts; recent form and spread. Do not use game spread or total as inputs to this layer, so it stays independent of the market.
2. **Consensus**: for a FanDuel line, the mean proportional no-vig chance at the identical line across other books with prices available by the forecast time, at least 2 books (report 3+ separately). Never include the book being bet. Record book count, spread between books and the oldest and newest price times.
3. **Blend**: logistic on consensus log-odds and the model's standardized gap, fitted on earlier months only. Compare consensus only, recalibrated consensus, and blend. Before enough history, use consensus only.
4. **One-sided alternate lines** (for example 15+ points, "Over 14.5" with no under): provide a documented function that estimates the fair chance by anchoring the model's distribution to the blended chance at the player's main line(s), shifting the projection so the main line matches, then reading the alternate line. Must be monotone and consistent with the main line. We have no free history for alternates, so mark it `unvalidated` in outputs, but test its accuracy where the same player and market has two or more different two-sided lines: anchor on one, predict the other, and report calibration.
5. **Report** (same report file, plain language first). Gates on FanDuel opening prices: chance >= 55, 58, 60, 65% with and without EV >= 0, and EV >= 0, 2, 4% alone. Include picks per game day, split by side, market, book count, price band, month, blowout risk, and weak injury information. Keep the random-pick control. State how many comparisons were made, and that opening prices differ from prices an hour before tip.
6. Re-test the standalone rules and the same-game correlations using the blend's residuals (actual minus predicted chance). The question for stage 3 is whether any rule still adds anything after the blend.
7. `--final` evaluates 2026-27 with everything frozen on data before 2026-10-01 plus the same monthly refits, and prints the pre-registered primary results first: log loss of blend vs consensus; calibration at 60%+; return at blend EV >= 0. DO NOT run it or look at 2026-27 outcomes.
8. `model-project --date` uses this model and, when prices exist for that date, outputs consensus, blend, fair price and EV.

Same ground rules and tests as STAGE2_BRIEF.md: leakage corruption test extended to every new feature, monthly fits only on earlier months, deterministic, under 20 minutes. Run pytest with `--basetemp data/pytest-tmp`, because a temp folder created by your sandbox is unreadable to the reviewer.
