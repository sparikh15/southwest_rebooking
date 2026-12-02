# Denver storm rebooking: agent-assist specification

| | |
|---|---|
| Status | Draft |
| Rules source | Storm Travel Waiver Fare Rules Bulletin (Denver, November 2026), issued 15 Nov 2026, Southwest Revenue Management |
| Evidence source | Denver Storm Rebooking Minutes Readout (call logs CL-001 to CL-060, n = 55 after exclusions) and interview INT-ROSALIND-01 |

This is the product specification. What the code implements, rule by rule, is in [docs/RULES.md](docs/RULES.md); why it was built that way is in [docs/DECISIONS.md](docs/DECISIONS.md).

## Scope of this implementation

| Implemented | Not implemented |
|---|---|
| Valid-flight filter: F2, F3, F4, complete data, at least one open seat, adjacent seats not greater than total | Fare-difference amounts (no fare data is read) |
| F1, the 18 to 23 Nov window, for `waiver_eligible = true` only (see [Open questions](#10-open-questions)) | Who approved a split: there is no agent sign-in, so the note says the agent confirmed it |
| Single flight, else `(n-1) + 1` split (6.1) | Revenue Management hand-off beyond telling the agent to ask a lead or hand off when no option exists |
| Effective seat availability: Supabase counts minus passengers already confirmed | Post-23-Nov request checks and alternate-airport requests (4.2) |
| Statuses `ready_to_confirm`, `split_party_confirm`, `no_option_found` | Waiver re-assessment, loyalty tiers, connections, notifications |
| On-screen waiver and fare-class text (4.3, 5) without amounts | Party-composition checks: the data has no ages, so every split carries a warning instead |
| Documentation line (4.4) and split cross-reference notes (6.2), shown for review and stored with Confirm | Writing that text into Southwest's systems: the agent records it there |
| An explicit agent Confirm for every booking; Confirm records the decision only | Booking, holding or documenting a seat in Southwest's systems |

## 1. Purpose

The tool suggests rebooking options to a contact-center agent. It never books on its own.

- The tool lists flights with open seats that satisfy the booking's rebooking requirements.
- The agent confirms the flight with the customer.
- The agent records the documentation line (the tool pre-fills it).
- For parties that cannot fit on one flight, the agent works the split party using the split rule in Section 6.

**Human-in-the-loop rule:** the agent confirms every booking. This includes single-flight rebookings and every flight in a split party. No flight is booked, held or documented without an explicit agent confirmation.

## 2. Inputs

Field names follow the bulletin.

### `cancelled_booking` (configurable with `CANCELLED_BOOKINGS_TABLE`)

| Field | Use |
|---|---|
| `waiver_eligible` | Decides which rule set applies (Section 3). Agents do not re-assess it. |
| `fare_class` | Wanna Get Away, Wanna Get Away Plus, Anytime, Business Select. Used for non-covered bookings (Section 5). |
| `fare_paid_usd` | Carries over unchanged to waiver rebookings. |
| `earliest_acceptable_departure` | Lower bound for any suggested flight. |
| Origin, destination, party size, party composition (adults/children), original confirmation number | Needed for matching, splitting and documentation. |

### `open_booking` (configurable with `OPEN_SEATS_TABLE`)

| Field | Use |
|---|---|
| `flight_status` | Must not be cancelled. |
| `departure_datetime` | Checked against the window and `earliest_acceptable_departure`. |
| `fare_class_open` | Used to price the difference on non-covered bookings only. |
| Open seats, seats together | Used to size the party. |

## 3. Eligibility: which rule set applies

- A booking is covered only when `waiver_eligible = true` (bulletin 1.3). Underlying scope: original flight cancelled 15 to 18 Nov 2026 inclusive, touching an affected station (1.1, 1.2).
- Affected stations: DEN, MDW, LAS, PHX, BWI, HOU, DAL, LAX, OAK, SAN, STL, MCO, BNA, SMF.
- The flag is the decision (1.4). The tool shows the result; agents do not look it up or re-read the waiver to decide eligibility.
- `waiver_eligible = false` means not covered, whatever the route or date. It follows Section 5, never the waiver treatment in Section 4.

## 4. Rules for waiver-eligible bookings (`waiver_eligible = true`)

### 4.1 Flight filter (hard constraints)

A flight is suggested only if all of these hold:

| # | Rule | Bulletin |
|---|---|---|
| F1 | `departure_datetime` is between 18 Nov 2026 and 23 Nov 2026, inclusive | 2.1 |
| F2 | Origin and destination airports are the same pair as the original booking | 2.2 |
| F3 | `flight_status` is not cancelled (scheduled and delayed are allowed) | 2.3 |
| F4 | `departure_datetime` is at or after `earliest_acceptable_departure` | 2.4 |
| F5 | Enough open seats for the party (or for the split, see Section 6) | n/a |

Earlier flights are never offered, even if seats are open (2.4). `fare_class_open` does not have to match the original `fare_class` (3.3).

### 4.2 Out of scope: route to Revenue Management

The tool does not suggest options for these. The agent is shown a hand-off to Southwest Revenue Management for manual review (2.5):

- Travel departing outside the 18 to 23 Nov window.
- Rebooking requests made after 23 Nov 2026.
- Alternate-airport requests (different arrival city or a nearby airport). Origin and destination must stay the same.

### 4.3 Fare treatment

| Rule | Bulletin |
|---|---|
| No fare difference in either direction: nothing collected if the new fare is higher, nothing refunded if lower | 3.1 |
| `fare_paid_usd` carries over unchanged (USD) | 3.2 |
| Customer keeps the benefits of the original fare class | 3.3 |
| No change fees or same-day change charges | 3.4 |

The tool states this treatment on screen next to the flight options, so the agent has the fare answer without leaving the screen.

### 4.4 Documentation

On confirmation the agent records:

```
STORM WAIVER DEN NOV26 <original confirmation number>
```

For a split party, the same line and the same original confirmation number are recorded on each rebooked flight (3.6).

## 5. Rules for bookings not covered (`waiver_eligible = false`)

Section 4.3 (fare treatment) does not apply. Each booking keeps the change and fare-difference rules of its original `fare_class` (bulletin 4.1):

| `fare_class` | Change permitted | Fare difference | Refund of unused value |
|---|---|---|---|
| Wanna Get Away | Yes | Collected if the open fare on the new flight is higher | Per standard fare rules |
| Wanna Get Away Plus | Yes | Collected if the open fare on the new flight is higher | Per standard fare rules |
| Anytime | Yes | Collected if higher | Refundable per standard rules |
| Business Select | Yes | Collected if higher | Refundable per standard rules |

Additional rules:

- Loyalty tier (None, A-List, A-List Preferred) does not change fare-difference treatment (4.2).
- Flights must still meet filters F2, F3 and F4 (4.3). Requests outside those limits go to Revenue Management for manual review.
- The documentation line in 4.4 is not recorded on non-covered bookings (bulletin 4.4).
- If the customer disputes the fare difference, the agent may ask a lead about an exception. The tool does not grant exceptions.

The bulletin does not say whether the travel window (F1) applies to non-covered bookings; it only requires 2.2 to 2.4. The implementation applies F1 only when `waiver_eligible = true`. See [Open questions](#10-open-questions).

## 6. Split party

Members of one party may be rebooked on more than one flight when inventory does not let the party travel together (3.5). A split party on an eligible booking is treated the same as a regular waiver rebooking: each member keeps the fare treatment in 4.3, and no fare penalty, change fee or fare difference applies because the party is split. Every flight used must meet Section 4.1.

### 6.1 Split options (the rule chosen for this project)

When no suitable flight has enough seats together for the whole party, the service presents all `(n-1) + 1` split options: the first leg has at least `n-1` adjacent seats and the second leg is a different flight with at least 1 open seat. For a party of 4 that is 3 + 1, never 2 + 2. A split is offered only when no valid flight seats the whole party together; a later flight that does is a single-flight option and is returned instead of a split.

Each option is only a suggestion. The customer must agree, then the agent confirms.

### 6.2 Split workflow

1. The tool detects that no single flight meets F1 to F5 for the whole party, or the agent requests a split.
2. The tool shows valid `(n-1) + 1` options across different flights (3 + 1 for a party of 4).
3. The agent presents the choice to the customer.
4. The customer agrees. Without agreement nothing is booked.
5. The agent confirms each booking.
6. The agent records the documentation line on each rebooked flight (4.4).
7. Cross-reference: the tool pre-fills each booking's note with the party-split reason, who approved it and the other booking's number, so whoever picks up at the gate can find the rest of the party (INT-ROSALIND-01 [00:14:34]). The agent reviews before saving.

### 6.3 Split guardrails

- Never suggest a split that leaves a child on a flight without an adult. (The service has no party-composition data and cannot check this; every split result carries a warning for the agent.)
- The tool does not move other passengers' seats and does not hold seats on its own. Any request needing seat moves goes to a lead, as in current practice (INT-ROSALIND-01 [00:13:43]).
- Flights with delayed status are allowed by the bulletin (2.3), but the tool flags them to the agent, who may reject them for a family (INT-ROSALIND-01 [00:12:52]).
- Both bookings in a split are one party: if either is not confirmed, the agent is warned that the other is still outstanding.

## 7. Agent workflow (end to end)

| Step | Who | What happens |
|---|---|---|
| 1. Load booking | Tool | Shows party, origin and destination, connection, `waiver_eligible`, `fare_class`, `earliest_acceptable_departure` in one view |
| 2. Route check | Tool | If travel or request is outside Section 4.2, show the Revenue Management hand-off and stop |
| 3. Find open flights | Tool | Lists flights meeting F1 to F5 with seats, status and (for non-covered) the fare difference |
| 4. Split, if needed | Tool + agent | Section 6 |
| 5. Customer choice | Agent | Agent offers options and the customer chooses |
| 6. Confirm | Agent | Agent confirms every booking |
| 7. Notify | Tool | Confirmation goes to the customer |
| 8. Document | Agent | Agent records the documentation line (eligible bookings only) and any promises made, using the pre-filled note |

## 8. Why these requirements (evidence)

The readout (n = 55 calls) identifies where agent minutes go. Averages are agent-started timers, and Rosalind's figures are estimates from memory, so neither is ground truth.

| Pain point | Evidence | Requirement it drives |
|---|---|---|
| Finding flights is the biggest step | 5.41 min average, about 38% of handle time. Seat screen shows one flight at a time (INT-ROSALIND-01 [00:01:09], [00:02:06]) | Workflow step 3: one list of eligible flights with seats |
| Many screen switches | 11.2 switches on pairs in the log; Rosalind reports about 11, and about 15 with a connection (INT-ROSALIND-01 [00:02:35], [00:03:27]) | Booking, fare flag and seats in one view |
| Waiver check never goes away | 3.03 min average; no eligible call under 1.6 min | Show eligibility and fare treatment on screen; agents do not re-read the bulletin (1.4) |
| Reseating is concentrated in larger parties | Solo about 0.05 min, pairs 2.3, parties of three or more about 7.1; those 11 calls are 20% of the sample and 65% of reseat minutes | Section 6 split flow |
| Split calls are expensive | Six split-party calls ran 20.7 to 25.1 min total, with 7.6 min reseat and 8.8 min hold | Show split options side by side so the agent is not paging and messaging a lead (INT-ROSALIND-01 [00:16:36]) |
| Manual notes | About 1.80 min average; typed by hand with no template (INT-ROSALIND-01 [00:03:45]) | Pre-filled documentation line and split cross-references |

## 9. Acceptance criteria

Status reflects this repository. "Partly" lists what is missing.

| # | Criterion | Status |
|---|---|---|
| A1 | A booking with `waiver_eligible = true` gets Section 4 treatment; `false` gets Section 5 treatment. Nothing re-assesses the flag. | Partly: window and on-screen fare text follow the flag; no fare amounts |
| A2 | No suggested flight is cancelled, earlier than `earliest_acceptable_departure`, or outside 18 to 23 Nov 2026. | Met for waiver-eligible bookings; non-covered bookings are not windowed (open question) |
| A3 | No suggested flight has a different origin or destination airport than the original booking. | Met |
| A4 | Out-of-window, post-23-Nov and alternate-airport requests show the Revenue Management hand-off and no flight suggestions. | Partly: `no_option_found` tells the agent to ask a lead or hand off; request dates and alternate airports are not inputs |
| A5 | Eligible rebookings show no fare difference and no change fee; the original `fare_paid_usd` carries over. | Partly: the text is shown; `fare_paid_usd` is not read |
| A6 | Non-covered rebookings show the fare difference from the table in Section 5 and never use the documentation line. | Partly: "a fare difference may be collected" is shown without amounts; no documentation line is ever written |
| A7 | For a party that cannot sit together, the tool shows `(n-1) + 1` across different flights (3 + 1 for a party of 4). | Met |
| A8 | A split is only booked after the customer agrees and the agent confirms. | Met: a split is never confirmed without the agent's click, and the page never books |
| A9 | `STORM WAIVER DEN NOV26 <original confirmation number>` is recorded on every rebooked flight of an eligible booking, split or not. | Met on the confirmation row, using `booking_id` as the confirmation number (open question) |
| A10 | Every booking in every path requires an explicit agent confirmation. | Met |

## 10. Open questions

- **Travel window for non-covered bookings.** The bulletin (4.3) requires only F2 to F4 for `waiver_eligible = false` and is silent on the 18 to 23 Nov window. The implementation therefore applies the window only to waiver-eligible bookings; a non-covered booking can be offered a flight after 23 Nov. Revenue Management should confirm whether that is intended.
- **Seat counts after a confirmation.** The implementation assumes Supabase open-seat counts are not updated when an agent confirms, and subtracts confirmed passengers itself (conservatively, from both the total and the largest block of adjacent seats). If another system starts updating the counts, the subtraction must be removed to avoid counting seats twice.
- **Original confirmation number.** `cancelled_booking` has no confirmation-number column, so the documentation line and split notes use `booking_id`. If the airline's record locator differs, add the column and use it in `documentation.confirmation_number`.
- **Time zones.** Times are shown exactly as stored. The 18 to 23 Nov window is checked on the stored timestamp's UTC date; if the stored times are local airport times, the boundary days may need a different rule.
