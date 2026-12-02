# Southwest Rebooking Rules Engine

Suggests replacement flights for a cancelled Denver storm booking. It never books or holds seats; every result needs the agent to confirm with the passenger.

## Rules

- A valid flight matches the booking route, is `scheduled` or `delayed`, has complete data, has at least one open seat, has `open_seats_adjacent_max <= open_seats_total`, and departs at or after the earliest acceptable time.
- If any valid flight has enough adjacent seats for the whole party, only single-flight options are returned and there is no split. Open seats total is not seats together. A later flight with enough seats together counts as a single flight, not a split.
- Otherwise the options are `(party_size - 1)` adjacent seats on one flight plus 1 seat on a different flight (3 + 1 for a party of 4, never 2 + 2).
- If no option exists the result is `NO SUGGESTION`.
- Each leg shows its status (`delayed`) and `weather_risk_flag`.
- Every split result has a warning to confirm that no child travels without an adult. The service has no party-composition data, so it cannot check this itself.
- `agent_confirmation_required` is always `true`.

Not implemented (see the scope note in `REBOOKING_SPEC.md`): the 18 to 23 Nov waiver window, the Revenue Management hand-off, fare differences, loyalty, connections, documentation lines and notifications.

## Setup

1. Copy `.env.example` to `.env` and fill it in. Never commit `.env`.
2. Run `python -m suggest_rebooking --booking-id BKG-10023 --json` (`--booking-id` is required).
3. Run the tests with `python -m unittest discover -s tests`.

Environment variables:

- `SUPABASE_URL`
- `SUPABASE_KEY` or `SUPABASE_ANON_KEY`
- `CANCELLED_BOOKINGS_TABLE` (default `cancelled_booking`)
- `OPEN_SEATS_TABLE` (default `open_booking`)
- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL` (required, no default)
- `OPENROUTER_TIMEOUT` (optional, default `15`)

Data comes only from Supabase, in pages of 1000 rows. A failed query stops with an error that names the problem. Rows missing a required value are skipped. There is no CSV or local fallback.

Columns read by the code:

- `cancelled_booking`: `booking_id`, `party_size`, `origin_airport`, `destination_airport`, `earliest_acceptable_departure`
- `open_booking`: `flight_no`, `origin_airport`, `destination_airport`, `departure_datetime`, `open_seats_total`, `open_seats_adjacent_max`, `flight_status`, `weather_risk_flag`

## Model step

The rules engine builds every valid option, best first, each with an integer id. With no options, the model is not called. Otherwise the model receives the booking facts and the options (no passenger names) and a fixed prompt in `openrouter_client.py`. It prefers the option where the whole party leaves soonest, and among options within 6 hours of each other, one without delayed or weather-risk legs. It replies `{"option_id": <int>, "reason": "<short>"}`.

The only check is that the id is an integer from the list, since the model can only choose what the rules built. A model pick has `source: "model"`. A timeout, HTTP error, bad JSON or unknown id returns the first rules option as `source: "rules_fallback"` with a `fallback_note`. Without an OpenRouter key and model, the rules option is returned the same way.

## Key prompt

This is `BUILD_PROMPT.md`, the brief the service was built from.

```markdown
Build a service that suggests replacement flights for a cancelled booking.
It only suggests. The agent confirms with the passenger; the service never
books or holds seats.

DATA
Use only rows from the Supabase booking and flight tables. Never invent a
flight. Skip rows with missing required values. If a query fails, stop with a
clear error; do not use cached or guessed data.

VALID FLIGHT
Same origin and destination as the booking, scheduled or delayed status only
(never cancelled), complete data, adjacent seats not greater than total seats,
at least one open seat, and departs at or after the earliest acceptable
departure.

RULES
1. If any valid flight has adjacent seats for the whole party, return only
   single-flight options and stop. No split. Open seats total is not seats
   together, and a later flight with enough seats together is still a single
   flight.
2. Otherwise return split options: (party_size - 1) adjacent seats on one
   flight plus 1 seat on a different valid flight. For a party of 4 that is
   3 + 1, never 2 + 2.
3. Label a split SPLIT PARTY and say why no single flight fits.
4. Never use the same flight twice or exceed a flight's open seats.
5. If no option exists, return NO SUGGESTION.
6. Show delayed status and weather risk on each leg.
7. Every split carries a warning to confirm that no child travels without an
   adult. The service does not know who is a child.

MODEL STEP
- The rules engine lists every valid option with an integer id. It is also the
  fallback.
- The model only chooses one option id. Reply JSON only:
  {"option_id": <int>, "reason": "<short>"}
- The model's instructions are a fixed prompt in openrouter_client.py. This
  file is not read at runtime.
- Send only booking facts and the options. Send no passenger names or other PII.
- Accept the id only if it is an integer from the list. Nothing else is
  validated, because the model can only choose among options the rules built.
- If the call, the JSON or the id fails, return the first rules option,
  labelled rules_fallback. If no options exist, never call the model.

CLI
python -m suggest_rebooking --booking-id <id> [--json]. The booking id is
required; never pick a booking by default.
```

## Worked example: BKG-10023

A. Nkemelu, party of 4, DEN to HOU, earliest 2026-11-18 10:30.

DEN to HOU flights at or after that time (open seats total / together):

- WN1020 18 Nov 14:50 6/2
- WN1046 19 Nov 07:20 3/3
- WN1060 19 Nov 14:50 0/0
- WN1086 20 Nov 07:20 9/2
- WN1100 20 Nov 14:50 1/1
- WN1126 21 Nov 07:20 7/2
- WN1140 21 Nov 14:50 13/3

WN1006 leaves before the earliest time and is excluded.

- All 4 together on WN1020? No. WN1020 has 6 open seats but only 2 together, so open seats total is not seats together.
- No flight has 4 seats together, so the result is a split: 3 together on WN1046 and 1 on WN1020. Three stay together, the fourth gets a real seat after the earliest time, and neither flight is overfilled.

Rules output (the CLI prints the same JSON):

```json
{"agent_confirmation_required": true, "booking_id": "BKG-10023", "legs": [{"departure": "2026-11-19T07:20:00+00:00", "flight_no": "WN1046", "open_seats_adjacent_max": 3, "open_seats_total": 3, "passengers": 3, "status": "scheduled", "weather_risk_flag": false}, {"departure": "2026-11-18T14:50:00+00:00", "flight_no": "WN1020", "open_seats_adjacent_max": 2, "open_seats_total": 6, "passengers": 1, "status": "scheduled", "weather_risk_flag": false}], "reason": "No single flight has enough adjacent seats; the party is split across two different flights.", "result": "SPLIT PARTY", "source": "rules", "warnings": ["Split party: the customer must agree. Confirm that no child travels without an adult before offering this; the service does not know who is a child."]}
```

With the model enabled, any listed 3 + 1 option is acceptable, for example WN1140 + WN1020.

## Testing

`python -m unittest discover -s tests`. `tests/test_rules.py` covers the rules, the model step and the OpenRouter client with a mocked HTTP layer. `tests/test_loader.py` covers Supabase parsing and paging with mocked HTTP. Nothing runs against a live service.

Verified locally: rules and model-step tests (18 passing). Not verified in this build: the loader tests, live Supabase data, live OpenRouter connectivity, and the chosen model's real replies.