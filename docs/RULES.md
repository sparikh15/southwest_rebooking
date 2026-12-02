# Rebooking rules as implemented

This is the exact behaviour of the code, rule by rule. The product requirements are in [SPEC.md](../SPEC.md); this page says how each one is implemented, where, and which test proves it. Rule ids (R1 to R13) are referenced in code comments.

All rules run on the server. The model never adds, removes or changes an option; it only picks one (R8).

## Valid flights

**R1. A flight is valid for a booking only if all of these hold.** These are checked in order; the first one a flight fails is its rejection reason, which feeds the counts in R7.

| Check | Rejection reason | Spec |
|---|---|---|
| Same origin and destination as the booking | `other_route` (not counted) | F2 |
| Status is `scheduled` or `delayed` | `cancelled` | F3 |
| Departs at or after `earliest_acceptable_departure` | `before_earliest` | F4 |
| Waiver window, see R2 | `outside_waiver_window` | F1 |
| `0 <= open_seats_adjacent_max <= open_seats_total` | `inconsistent_seat_data` | complete data |
| At least one open seat | `no_open_seats` | F5 |

Rows missing any required value never reach the rules: the loader skips them. Delayed flights are allowed but every leg carries its status and `weather_risk_flag`, and the page shows them as badges.

Code: `rejection_reason`, `flight_is_valid` in [suggest_rebooking.py](../suggest_rebooking.py); required columns in `parse_booking` and `parse_flight` in [supabase_loader.py](../supabase_loader.py).
Tests: `test_excluded_flights`, `test_delayed_is_allowed_and_visible_on_the_leg`, `test_null_required_rows_are_skipped`, `test_rows_missing_waiver_or_cancellation_time_are_skipped`.

**R2. Waiver window.** When `waiver_eligible = true`, the departure's UTC date must be 18 to 23 Nov 2026 inclusive. When `false`, no window applies (the bulletin is silent; an open question in SPEC.md).

Code: `WAIVER_WINDOW`, `in_waiver_window`. Test: `test_waiver_window_applies_only_to_waiver_eligible_bookings`.

## Options

**R3. Single flight first.** If any valid flight's `open_seats_adjacent_max` is at least the party size, only single-flight options exist. Open seats total is not seats together, and a later flight that seats everyone together is still a single flight, never a split.

Tests: `test_total_seats_is_not_seats_together`, `test_single_flight_stops_with_no_split_and_no_warning`, `test_a_later_flight_with_four_together_beats_any_split`.

**R4. Otherwise split `(n-1) + 1`.** `n-1` passengers side by side on one valid flight with `open_seats_adjacent_max >= n-1`, plus 1 passenger on a different valid flight (any valid flight has at least one seat). A party of 4 is 3 + 1, never 2 + 2. A party of 1 is never split. Every split carries the warning to confirm no child travels without an adult, because the data has no ages.

Tests: `test_bkg_10023_is_three_on_wn1046_and_one_on_wn1020`, `test_split_legs_are_different_flights`, `test_party_of_one_is_never_split`.

**R5. Order and ids.** Options are sorted by the latest departure among their legs (when the whole party has left), then each leg's departure, then flight number, and numbered 1..n. The order is deterministic, so option 1 is always the same for the same data.

Test: `test_options_are_ordered_soonest_first_and_ids_are_sequential`.

Code for R3 to R5: `valid_options`.

## Seats already used

**R6. Effective availability.** Supabase seat counts are assumed not to change when an agent confirms. Before any rule runs, every confirmed leg in `rebooking_confirmation` is subtracted from its flight (matched on `flight_no` and departure):

```
open_seats_total        = max(0, open_seats_total - passengers)
open_seats_adjacent_max = max(0, open_seats_adjacent_max - passengers)
```

Subtracting from the adjacent block too is conservative: it can under-state seats side by side, never over-state them.

Code: `effective_flights`. Tests: `test_effective_availability_subtracts_confirmed_passengers`, `test_confirming_seats_already_used_returns_409_and_a_fresh_suggestion`.

## The one suggestion

**R7. No option.** With no valid option the status is `no_option_found`, the model is not called, and the row explains why with counts per rejection reason (R1) plus the largest block of seats side by side among valid flights. Confirm is disabled; the agent is told to ask a lead or hand off to Revenue Management.

Code: `suggest`, `why_no_option`. Tests: `test_no_options_means_the_model_is_never_called`, `test_no_option_row_explains_why`, `test_no_option_cannot_be_confirmed`.

**R8. The model picks one option id.** It receives the five booking facts (id, party size, origin, destination, earliest departure) and the options, each leg with its passenger count. Never a passenger name, cancellation time, waiver flag or fare class. The reply is accepted only if `option_id` is a real integer (`true` and `1.0` are rejected) naming a listed option. The fixed prompt asks for the option where the whole party leaves soonest; among options within 6 hours of that, no delayed leg and no weather risk; then the lowest id.

Code: `SYSTEM_PROMPT`, `model_payload`, `pick_with_openrouter` in [openrouter_client.py](../openrouter_client.py). Tests: `test_valid_option_id_is_accepted`, `test_request_carries_only_booking_facts_and_option_facts`, `test_payload_never_contains_the_passenger_name_or_new_fields`.

**R9. Fallback.** Any model problem returns option 1 from R5, with `source: "rules_fallback"` and a `fallback_note` giving the real reason: not configured, `HTTP 401 User not found.`, `timed out`, an unknown id, and so on. The note never contains a key or URL. The page labels such rows "Model unavailable, rules suggestion". A rules fallback is a real, valid flight, never an invented one.

Tests: `test_every_failure_falls_back_to_the_rules`, `test_unconfigured_model_uses_rules_and_says_so`, `test_failure_reason_is_specific_and_has_no_key`, `test_slow_model_falls_back_to_labelled_rules_suggestion_within_the_timeout`.

**R10. Status.** One flight: `ready_to_confirm`. Split: `split_party_confirm`. No option: `no_option_found`. Every row has exactly one suggestion.

Tests: `test_every_row_has_exactly_one_suggestion_with_a_valid_status`, `test_no_suggestion_breaks_the_rules` (40 random bookings against 40 random flights; checks R1 to R4 and R10 on every row).

## Confirm

**R11. Confirm re-checks, then records.** On Confirm the server reloads the data, applies R6, and accepts only if the legs shown are still one of the valid options. Otherwise it answers 409 `seats_gone` and the page refreshes that row with a new suggestion. On success it inserts one row into `rebooking_confirmation`; `booking_id` is the primary key, so a booking can never be confirmed twice (409 `already_confirmed`). Confirm records the agent's decision; nothing books, holds or documents a seat.

Code: `RebookingService.confirm` in [rebooking_service.py](../rebooking_service.py). Tests: `test_confirm_removes_the_booking_and_a_second_confirm_is_rejected`, `test_primary_key_conflict_is_reported_as_already_confirmed`, `test_confirming_seats_already_used_returns_409_and_a_fresh_suggestion`.

**R12. Timing.** The clock for a booking starts on the agent's first open and stops at Confirm; reopening does not restart it. `opened_at`, `confirmed_at` and `elapsed_seconds` are stored on the confirmation row. A booking confirmed without being opened is stored without timing.

Tests: `test_opened_at_is_kept_from_the_first_open_and_elapsed_is_computed_from_it`, `test_confirm_without_opening_is_not_timed`.

## What is recorded with Confirm

**R13. Documentation line and split notes.** The panel shows, for review before Confirm, exactly the text that Confirm stores on the confirmation row:

- `documentation_line`: `STORM WAIVER DEN NOV26 <confirmation number>` for waiver-eligible bookings; none for bookings not covered (bulletin 4.4). The confirmation number is `booking_id`, because the data has no separate column (open question in SPEC.md).
- `notes`: for a split, one note per flight saying how many passengers are on this flight, how many are on the other flight with its number and departure, the reason, and the cancelled flight when known. Whoever picks up either flight can find the rest of the party from the booking number. Notes never contain a passenger name; names stay in their own field.

The server builds the text (`documentation.py`) and rebuilds it on Confirm from the same suggestion, so what is stored is what the agent reviewed. A booking with no option records nothing.

Tests: `tests/test_documentation.py`, `test_missing_confirmation_columns_say_how_to_fix_it`.

## Worked example: BKG-10023

A. Nkemelu, party of 4, DEN to HOU, earliest 2026-11-18 10:30 UTC, waiver eligible, nothing yet confirmed.

| Flight | Departs (UTC) | Open seats | Side by side | Result |
|---|---|---|---|---|
| WN1006 | 18 Nov 07:20 | 4 | 2 | rejected: before earliest |
| WN1020 | 18 Nov 14:50 | 6 | 2 | valid |
| WN1046 | 19 Nov 07:20 | 3 | 3 | valid |
| WN1060 | 19 Nov 14:50 | 0 | 0 | rejected: no open seats |
| WN1086 | 20 Nov 07:20 | 9 | 2 | valid |
| WN1100 | 20 Nov 14:50 | 1 | 1 | valid |
| WN1126 | 21 Nov 07:20 | 7 | 2 | valid |
| WN1140 | 21 Nov 14:50 | 13 | 3 | valid |

1. R3: no valid flight has 4 side by side. WN1020 has 6 open seats but only 2 together.
2. R4: the flights with at least 3 side by side are WN1046 and WN1140. Each pairs with any other valid flight for the fourth passenger.
3. R5: the option whose whole party has left soonest is WN1046 (19 Nov 07:20) + WN1020 (18 Nov 14:50). That is option 1.
4. Status `split_party_confirm`; the page says "3 passengers, including A. Nkemelu, seated together on WN1046" and "1 passenger on WN1020", with the warning about children.
5. R13: Confirm stores `STORM WAIVER DEN NOV26 BKG-10023` and two notes. The one for WN1020 begins "PARTY SPLIT BKG-10023, party of 4. This flight WN1020 2026-11-18T14:50:00+00:00: 1 passenger. Rest of party: 3 passengers including the lead passenger on WN1046 departing 2026-11-19T07:20:00+00:00. Reason: no flight had 4 seats side by side."

If another agent then confirms 3 passengers on WN1046, R6 leaves it 0 side by side, Confirm for BKG-10023 returns 409, and the refreshed suggestion is WN1140 + WN1020.

Reproduce: `python -m unittest tests.test_rebooking tests.test_service -v`. Against live data: `python -m suggest_rebooking --booking-id BKG-10023 --json`.
