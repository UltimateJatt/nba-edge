# Stage 4 method

The app reads private saved data and never places bets. Run one Waitress process.
The process owns one shared job slot and one rolling login failure list.
Session cookies expire after 30 days. HTTPS must reach Flask as HTTPS for Secure cookies.
Use a trusted private network for LAN mode. No proxy headers are trusted by the app.

## Collection and prices

Refresh estimates 15 credits per scheduled game with a future tip today in ET.
The web collector limits paid event odds to that date. Budget limits, event matching,
schedule changes and actual market coverage can change the cost. Credits left come
from the latest available Odds API response in the run. Missing headers mean unknown.
Failed or skipped odds steps keep the previous picks. Other missing data is flagged.
The UI shows the oldest confirmation among upcoming qualifying prices, falling back
to all qualifying prices after games start. Runs before this migration have no pool.
Saved prices include the oldest supporting book confirmation. A stale selected game
blocks calculation, as does a stale run. Refresh before quoting again.
The quote applies to one saved set of legs. Same-game probability is approximate.
A quote below the promotion minimum gets SKIP even if its boosted price looks good.

## Money and results

Only a good quoted boost can suggest money. It uses the smallest of $6, the promotion
maximum and the unused part of $20 for that slate. Zero means no suggestion.
Logging records the actual stake and quote against the original live run, even after
a later refresh or tip. Time is the server time of entry. Removed bets remain stored.
Real results include every nonremoved actual bet, even from a superseded run.
Filtering those by the last revision would erase real spending. Unplaced CLI boosts
never enter results. Paper tickets use $5/$4/$3/$2 and never consume the real limit.
The CLI grade summary retains its latest-run view. Web accuracy uses displayed picks
from the last live run strictly before each saved tip, even if that run dropped a pick.
A paper ticket locks at its earliest leg's saved tip. Count only the first such locked
ticket per kind per night. Never splice together legs from different revisions.
Settled stakes include refunds. Pending stakes are separate. Sample sizes count wins
and losses only. Voids and pushes reduce a ticket using Stage 3's product estimate,
so actual book settlements can differ. Postponed or moved-to-another-date legs void.
Results runs the existing three-prior-day stats update and regrades saved dates for
corrections. Tonight's finals need saved boxes or the next day's update.

## Lookup

Injuries show the latest available live NBA report for the selected date's teams
and current BallDontLie entries separately. Missing submissions include absent teams.
Player averages use the latest season with played boxes. Lines use recent Odds API
FanDuel prices and the existing other-book estimates, independent of pick eligibility.
