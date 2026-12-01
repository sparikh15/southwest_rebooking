# Southwest Rebooking Rules Engine

This service suggests replacement flights for cancelled Denver storm bookings. It never books or holds seats; every result requires agent confirmation.

## Rules

- A valid flight matches the booking route, has `scheduled` or `delayed` status, has complete required data, has `open_seats_adjacent_max <= open_seats_total`, and departs at or after the earliest acceptable time.
- If one or more valid flights has enough adjacent seats for the whole party, return only single-flight options. Open seats total is not adjacent-seat inventory.
- Otherwise, return split options containing `(party_size - 1)` adjacent seats on one flight and 1 seat on a different flight.
- If no option exists, return `NO SUGGESTION`.
- Delayed status and weather risk are included on each leg.
- `agent_confirmation_required` is always `true`.

## Setup

1. Copy `.env.example` to `.env`.
2. Set Supabase and OpenRouter values.
3. Run `python -m suggest_rebooking --booking-id BKG-10023 --json`.

Environment variables:

- `SUPABASE_URL`
- `SUPABASE_KEY` or `SUPABASE_ANON_KEY`
- `CANCELLED_BOOKINGS_TABLE` (default `cancelled_booking`)
- `OPEN_SEATS_TABLE` (default `open_booking`)
- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL` (required, no default)
- `OPENROUTER_TIMEOUT` (optional, default `15`)

Data comes only from Supabase. Supabase queries are paged in sets of 1000. A failed query stops with an error; incomplete required rows are skipped.

Columns read by the code:

- `cancelled_booking`: `booking_id`, `party_size`, `origin_airport`, `destination_airport`, `earliest_acceptable_departure`
- `open_booking`: `flight_no`, `origin_airport`, `destination_airport`, `departure_datetime`, `open_seats_total`, `open_seats_adjacent_max`, `flight_status`, `weather_risk_flag`

## Model step

The deterministic rules engine builds `valid_options()`. If it has no options, the model is not called. Otherwise it receives only the booking facts and allowed options. The model returns `{"option_id": <int>, "reason": "<short>"}`. The code accepts the ID only if it is in the listed option IDs; all other failures use the earliest deterministic single flight or soonest deterministic split as `rules_fallback`.

Passenger names and other PII are not sent.

## Key prompt

```markdown
Build a service that suggests replacement flight(s) for a cancelled booking.
It only suggests. The agent confirms with the passenger, and the service
never books or holds seats.

DATA (Supabase only, no CSV files, no local fallback)
- Cancelled bookings table: booking_id, party_size, lead_passenger_name,
  origin_airport, destination_airport, earliest_acceptable_departure, ...
- Flight seat availability table: flight_no, origin_airport,
  destination_airport, departure_datetime, open_seats_total,
  open_seats_adjacent_max, flight_status, weather_risk_flag, ...
- Use only flights from these tables. Never invent a flight.
- If a query fails, stop with a clear error. Do not guess or use cached data.

VALID FLIGHT
Same origin and destination as the booking, not cancelled (scheduled or
delayed is allowed), complete data (no null or inconsistent seat values),
and departs at or after earliest_acceptable_departure.

RULES
1. If any valid flight has enough seats TOGETHER for the whole party,
   suggest it and stop. Open seats total is not seats together.
2. Otherwise find a valid flight with (n-1) seats together and a DIFFERENT
   valid flight with at least 1 open seat.
3. Label a valid split SPLIT PARTY and explain why no single flight fits.
4. Never use the same flight twice or exceed a flight's open seats.
5. If no valid option exists, return NO SUGGESTION.
6. Flag delayed flights and weather risk.

OPENROUTER MODEL
- The rules engine is the oracle and fallback.
- Send only booking facts and valid options; send no passenger names.
- The model returns only {"option_id": <int>, "reason": "<short>"}.
- Accept an option ID only if it is one of the listed IDs.
- Any call, JSON or option-ID failure falls back deterministically.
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

WN1006 leaves before the earliest time. All 4 together on WN1020 is incorrect because 6 total seats does not mean 4 together.

The actual deterministic output is:

```json
{"agent_confirmation_required":true,"booking_id":"BKG-10023","legs":[{"departure":"2026-11-19T07:20:00+00:00","flight_no":"WN1046","open_seats_adjacent_max":3,"open_seats_total":3,"passengers":3,"status":"scheduled","weather_risk_flag":false},{"departure":"2026-11-18T14:50:00+00:00","flight_no":"WN1020","open_seats_adjacent_max":2,"open_seats_total":6,"passengers":1,"status":"scheduled","weather_risk_flag":false}],"reason":"No single flight has enough adjacent seats; the party is split across two different flights.","result":"SPLIT PARTY","source":"rules"}
```

With the model, any listed 3 + 1 option is acceptable, for example WN1140 + WN1020.

## Testing

The normal suite is fully offline and mocked. Live Supabase/OpenRouter tests are not enabled by default.

Verified locally: unit rules, option validation, mocked HTTP/model fallbacks, Supabase parsing and pagination. Not verified: live Supabase data, live OpenRouter connectivity, or the selected live model response.
