REBOOKING_SPEC.md

Denver storm rebooking: agent-assist specification

	
Status	Draft
Rules source	Storm Travel Waiver Fare Rules Bulletin (Denver, November 2026), issued 15 Nov 2026, Southwest Revenue Management
Evidence source	Denver Storm Rebooking Minutes Readout (call logs CL-001 to CL-060, n = 55 after exclusions) and interview INT-ROSALIND-01
1. Purpose

The tool suggests rebooking options to a contact center agent. It never books on its own.

The tool lists flights with open seats that satisfy the booking's rebooking requirements.
The agent confirms the flight with the customer.
The agent records the documentation line (the tool pre-fills it).
For parties that cannot fit on one flight, the agent works the split party using the split rule in Section 6.

Human-in-the-loop rule: the agent confirms every booking. This includes single-flight rebookings and every flight in a split party. No flight is booked, held, or documented without an explicit agent confirmation.

2. Inputs

Field names follow the bulletin.

cancelled_bookings_denver_storm.csv

Field	Use
waiver_eligible	Decides which rule set applies (Section 3). Agents do not re-assess it.
fare_class	Wanna Get Away, Wanna Get Away Plus, Anytime, Business Select. Used for non-covered bookings (Section 5).
fare_paid_usd	Carries over unchanged to waiver rebookings.
earliest_acceptable_departure	Lower bound for any suggested flight.
Origin, destination, party size, party composition (adults/children), original confirmation number	Needed for matching, splitting and documentation.

flight_seat_availability.csv

Field	Use
flight_status	Must not be cancelled.
departure_datetime	Checked against the window and earliest_acceptable_departure.
fare_class_open	Used to price the difference on non-covered bookings only.
Open seats, seats together	Used to size the party.
3. Eligibility: which rule set applies
A booking is covered only when waiver_eligible = true (bulletin 1.3). Underlying scope: original flight cancelled 15 to 18 Nov 2026 inclusive, touching an affected station (1.1, 1.2).
Affected stations: DEN, MDW, LAS, PHX, BWI, HOU, DAL, LAX, OAK, SAN, STL, MCO, BNA, SMF.
The flag is the decision (1.4). The tool shows the result; agents do not look it up or re-read the waiver to decide eligibility.
waiver_eligible = false means not covered, whatever the route or date. It follows Section 5, never Section 4's waiver treatment below.
4. Rules for waiver-eligible bookings (waiver_eligible = true)
4.1 Flight filter (hard constraints)

A flight is suggested only if all of these hold:

#	Rule	Bulletin
F1	departure_datetime is between 18 Nov 2026 and 23 Nov 2026, inclusive	2.1
F2	Origin and destination airports are the same pair as the original booking	2.2
F3	flight_status is not cancelled (scheduled and delayed are allowed)	2.3
F4	departure_datetime is at or after earliest_acceptable_departure	2.4
F5	Enough open seats for the party (or for the split, see Section 6)	n/a

Earlier flights are never offered, even if seats are open (2.4). fare_class_open does not have to match the original fare_class (3.3).

4.2 Out of scope: route to Revenue Management

The tool does not suggest options for these. The agent is shown a hand-off to Southwest Revenue Management for manual review (2.5):

Travel departing outside the 18 to 23 Nov window.
Rebooking requests made after 23 Nov 2026.
Alternate-airport requests (different arrival city or a nearby airport). Origin and destination must stay the same.
4.3 Fare treatment
Rule	Bulletin
No fare difference in either direction: nothing collected if the new fare is higher, nothing refunded if lower	3.1
fare_paid_usd carries over unchanged (USD)	3.2
Customer keeps the benefits of the original fare class	3.3
No change fees or same-day change charges	3.4

The tool should state this treatment on screen next to the flight options, so the agent has the fare answer without leaving the screen.

4.4 Documentation

On confirmation the agent records:

STORM WAIVER DEN NOV26 <original confirmation number>

For a split party, the same line and the same original confirmation number are recorded on each rebooked flight (3.6).

5. Rules for bookings not covered (waiver_eligible = false)

Section 4.3 (fare treatment) does not apply. Each booking keeps the change and fare-difference rules of its original fare_class (bulletin 4.1):

fare_class	Change permitted	Fare difference	Refund of unused value
Wanna Get Away	Yes	Collected if the open fare on the new flight is higher	Per standard fare rules
Wanna Get Away Plus	Yes	Collected if the open fare on the new flight is higher	Per standard fare rules
Anytime	Yes	Collected if higher	Refundable per standard rules
Business Select	Yes	Collected if higher	Refundable per standard rules

Additional rules:

Loyalty tier (None, A-List, A-List Preferred) does not change fare-difference treatment (4.2).
Flights must still meet filters F2, F3 and F4 (4.3). Requests outside those limits go to Revenue Management for manual review.
The documentation line in 4.4 is not recorded on non-covered bookings (4.4 of the bulletin).
If the customer disputes the fare difference, the agent may ask a lead about an exception. The tool does not grant exceptions.

Note: the bulletin does not say whether the 15 to 23 Nov travel window (F1) applies to non-covered bookings. It only requires 2.2 to 2.4. See Open Questions.

6. Split party

Members of one party may be rebooked on more than one flight when inventory does not let the party travel together (3.5). A split party on an eligible booking is treated the same as a regular waiver rebooking: each member keeps the fare treatment in 4.3, and no fare penalty, change fee or fare difference applies because the party is split. Every flight used must meet Section 4.1.

6.1 Split options (the rule chosen for this project)

When no single suitable flight has enough seats together for the whole party, the tool presents these options to the agent, in this order:

A later flight with four seats that still meets Section 2. The whole party stays together on one later flight that satisfies F1 to F4 (window, same airport pair, not cancelled, at or after earliest_acceptable_departure). This is preferred over splitting.
Two and two, with an adult on each flight. If no such flight exists, the party is divided into two groups of two across two flights, and each flight carries at least one adult. Both flights must meet F1 to F4.

Each option is only a suggestion. The customer must agree, then the agent confirms.

6.2 Split workflow
Tool detects that no single flight meets F1 to F5 for the whole party, or that the agent has requested a split.
Tool shows Option 1 (later flight for the whole party) if available, then Option 2 (two and two with an adult on each).
The agent presents the choice to the customer.
Customer agrees. Without agreement nothing is booked.
Agent confirms each booking.
The agent records the documentation line on each rebooked flight (4.4).
Cross-reference: the tool pre-fills each booking's note with the party-split reason, who approved it, and the other booking's number, so whoever picks up at the gate can find the rest of the party (INT-ROSALIND-01 [00:14:34]). The agent reviews before saving.
6.3 Split guardrails
Never suggest a split that leaves a child on a flight without an adult.
The tool does not move other passengers' seats and does not hold seats on its own. Any request needing seat moves goes to a lead, as in current practice (INT-ROSALIND-01 [00:13:43]).
Flights with delayed status are allowed by the bulletin (2.3) but the tool should flag them to the agent, since the agent may reject them for a family (INT-ROSALIND-01 [00:12:52]).
Both bookings in a split are one party: if either is not confirmed, the agent is warned that the other is still outstanding.
7. Agent workflow (end to end)
Step	Who	What happens
1. Load booking	Tool	Shows party, origin and destination, connection, waiver_eligible, fare_class, earliest_acceptable_departure in one view
2. Route check	Tool	If travel or request is outside Section 4.2, show the Revenue Management hand-off and stop
3. Find open flights	Tool	Lists flights meeting F1 to F5 with seats, status and (for non-covered) the fare difference
4. Split, if needed	Tool + agent	Section 6
5. Customer choice	Agent	Agent offers options and the customer chooses
6. Confirm	Agent	Agent confirms every booking
7. Notify	Tool	Confirmation goes to the customer
8. Document	Agent	Agent records the documentation line (eligible bookings only) and any promises made, using the pre-filled note
8. Why these requirements (evidence)

The readout (n = 55 calls) identifies where agent minutes go. Averages are agent-started timers, and Rosalind's figures are estimates from memory, so neither is ground truth.

Pain point	Evidence	Requirement it drives
Finding flights is the biggest step	5.41 min average, about 38% of handle time. Seat screen shows one flight at a time (INT-ROSALIND-01 [00:01:09], [00:02:06])	Section 3 of the workflow: one list of eligible flights with seats
Many screen switches	11.2 switches on pairs in the log; Rosalind reports about 11, and about 15 with a connection (INT-ROSALIND-01 [00:02:35], [00:03:27])	Booking, fare flag, and seats in one view
Waiver check never goes away	3.03 min average; no eligible call under 1.6 min	Show eligibility and fare treatment on screen; agents do not re-read the bulletin (1.4)
Reseating is concentrated in larger parties	Solo about 0.05 min, pairs 2.3, parties of three or more about 7.1; those 11 calls are 20% of the sample and 65% of reseat minutes	Section 6 split flow
Split calls are expensive	Six split-party calls ran 20.7 to 25.1 min total, with 7.6 min reseat and 8.8 min hold	Show split options side by side so the agent is not paging and messaging a lead (INT-ROSALIND-01 [00:16:36])
Manual notes	About 1.80 min average; typed by hand with no template (INT-ROSALIND-01 [00:03:45])	Pre-filled documentation line and split cross-references
9. Acceptance criteria
[ ] A booking with waiver_eligible = true gets Section 4 treatment; false gets Section 5 treatment. Nothing re-assesses the flag.
[ ] No suggested flight is cancelled, earlier than earliest_acceptable_departure, or outside 18 to 23 Nov 2026.
[ ] No suggested flight has a different origin or destination airport than the original booking.
[ ] Out-of-window, post-23-Nov and alternate-airport requests show the Revenue Management hand-off and no flight suggestions.
[ ] Eligible rebookings show no fare difference and no change fee; the original fare_paid_usd carries over.
[ ] Non-covered rebookings show the fare difference from the table in Section 5 and never use the documentation line.
[ ] For a party that cannot sit together, the tool shows (1) a later flight with seats for everyone that still meets Section 2, then (2) two and two with an adult on each flight.
[ ] A split is only booked after the customer agrees and the agent confirms.
[ ] STORM WAIVER DEN NOV26 <original confirmation number> is recorded on every rebooked flight of an eligible booking, split or not.
[ ] Every booking in every path requires an explicit agent confirmation.

## Supabase and OpenRouter integration

### Environment variables

Configure the service through environment variables (or a local `.env` file):

- `SUPABASE_URL`
- `SUPABASE_KEY` or `SUPABASE_ANON_KEY`
- `CANCELLED_BOOKINGS_TABLE` (default `cancelled_booking`)
- `OPEN_SEATS_TABLE` (default `open_booking`)
- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL` (no built-in fallback model is assumed)
- `OPENROUTER_TIMEOUT` (optional, default 15 seconds)

Copy `.env.example` to `.env`. Never commit `.env` or service keys. The local `.env` file is ignored by Git.

The configured tables are:

- `cancelled_booking`: `booking_id`, `party_size`, `origin_airport`, `destination_airport`, `earliest_acceptable_departure`, and the additional booking fields described by the table schema.
- `open_booking`: `flight_no`, `origin_airport`, `destination_airport`, `departure_datetime`, `open_seats_total`, `open_seats_adjacent_max`, `flight_status`, `weather_risk_flag`, and the additional flight fields described by the table schema.

Supabase rows are paged in groups of 1000. Real boolean, integer, and timezone-aware timestamp values are normalized to the existing parsers' conventions. Any row with a null required field is skipped.

### Model-picks-rules-validate flow

For a booking, the deterministic `suggest()` result is always calculated first and is the oracle. If it returns `NO SUGGESTION`, OpenRouter is not called.

Otherwise, OpenRouter receives only booking ID, party size, route, earliest acceptable departure, and the valid candidate-flight fields needed for the choice. Passenger names and other PII are not sent.

The model's JSON response is parsed defensively and retried once if JSON parsing fails. It is never authoritative: the flight numbers, outcome type, party split, seat counts, route, status, departure window, and earliest-time requirements are validated locally against the rules engine.

A validated model result includes `source: "model"` and the model reason. Any timeout, HTTP error, malformed/non-JSON reply, invented flight, or failed validation produces the deterministic result with `source: "rules_fallback"`, a short fallback note, and `agent_confirmation_required: true`. The service never books or holds seats.

### CLI

Run with Supabase:

```sh
python -m suggest_rebooking --booking-id BKG-10023 --json
```

Keep `--booking-id` and `--json`. All booking and flight data is loaded only from the configured Supabase tables; there is no CSV fallback or local data source.

### BKG-10023 example

The deterministic BKG-10023 example (A. Nkemelu, party of 4, DEN to HOU) remains a rules-engine result. The model may select any valid 3 + 1 pair accepted by the rules; for example, `WN1046 (3) + WN1020 (1)` or `WN1140 (3) + WN1020 (1)` is valid. The model never changes or overrides the deterministic outcome.

### Testing status

The normal unittest suite runs fully offline with mocked Supabase and OpenRouter HTTP clients. Live service tests are opt-in only and should require an environment flag; they are never run by default.

Verified locally: offline unit tests, Supabase-type parsing, pagination behavior in mocked HTTP tests, model fallback behavior, and rules validation.
Not verified live: actual Supabase credentials/data, actual OpenRouter connectivity, and the selected model's live response format.


### Build Promt

Prompt in BUILD_PROMPT.md
