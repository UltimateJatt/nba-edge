# Stage 3 method

All estimates are unproven. No command places a bet.
Use python -m nba_research.cli followed by one of these commands.

- picks --date 2026-12-16 --at 2026-12-16T18:00:00-05:00 --json
- boost --percent 30 --min-legs 3 --max-bet 6 --min-odds +200
- boost --percent 30 --min-legs 3 --game 123 --quote +280
- grade --date 2026-12-16

Dates and offset-free timestamps use Eastern time. Boost accepts the same replay options.
Supply American odds. A quote requires the game ID to avoid applying it to other games.
Check that the refreshed legs match the quote. US prices require Ontario confirmation.

## Observations and replay limits

Use half-open change-log intervals and the latest live report available at the cutoff.
Match each Odds API event URL to a game through an opening row's run and exact fetch time.
Require a successful call on that URL in the last 20 minutes while the row was open.
Check requested books when logged. Unlinked events cannot confirm prices.
Spreads use the median open home line from the existing game feed, with reversed away
lines as fallback. The Odds API collector only supplies props.
The new migration preserves overwritten injury confirmations and box corrections.
Legacy boxes have no fetch time. They count from migration time, so earlier replays
may lack ten games. Use only dates before both the slate and the Eastern observation day.
Earlier overwritten injury confirmations cannot be recovered. Mutable team/player names,
schedule metadata and rematched report identities have no complete historical versions.
Replays assume these identifiers and mappings remain stable. Tip and state use the log.

## Selection and stakes

The 60-70% target is descriptive. Apply the price and return gates in PLAN.md.
Alternate Overs use sigmoid(0.948 * logit(mean implied) - 0.237).
Main sides average proportional no-vig chances. Prefer a passing alternate.
For the scorer comparison use up to ten played games for every eligible teammate,
including those without props. Block all tied leaders. Counts may overlap.
A missing former line is reported as unavailable or stale. Replays compare only
with live runs as of their cutoff. store.saved reads a run without consulting odds.

Each live command replaces the current proposed slate. Never add stakes across revisions.
Only the first boost counts. Alternatives are substitutes. The cap covers proposals,
since there is no record of placed bets. Same-game chance uses the product approximation.
Use the quote for the combined minimum when available. A quote cannot price a reduced
ticket after a push or void, so use the remaining product with the same profit boost.

## Grading

Grade all saved runs, reporting only the latest live slate to avoid counting revisions.
Include boost-only legs. Report resolved wins and losses by label, excluding refunds.
Use flat units for picks and stake-weighted net returns for tickets, including hypothetical
quotes and skipped suggestions. Results are research estimates, not account settlements.
No final box data means pending. A missing component in a played box also stays pending.
