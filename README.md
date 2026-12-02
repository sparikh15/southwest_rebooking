# Southwest Rebooking Rules Engine

Suggests replacement flights for a cancelled Denver storm booking. It never books or holds seats; every result needs the agent to confirm with the passenger.

A React page for contact-center agents (in `web/`) shows every cancelled booking still waiting, with one suggestion per row, served by the Python service in `server.py`.

## Minutes readout

<!-- PLACEHOLDER: replace with the Google Doc link (anyone with the link can view). -->
**PLACEHOLDER:** link to the minutes readout Google Doc goes here.

## Screenshot

<!-- PLACEHOLDER: capture from a real run, save as docs/screenshot-split-party-confirmed.png, then replace this line with:
![BKG-10023 split_party_confirm confirmed](docs/screenshot-split-party-confirmed.png) -->
**PLACEHOLDER:** screenshot of the page with the family of four's (BKG-10023) suggestion labelled `split_party_confirm` and confirmed. See `docs/SCREENSHOT_PLACEHOLDER.md`.

## Claude Code instruction

The page was built from `docs/PAGE_PROMPT.md`. Its key instruction:

> "Build one React page where a contact-center agent sees every cancelled booking still waiting, newest cancellation first, with exactly one model-suggested rebooking per row, and can check the flight, seats, departure time and waiver status and click Confirm without leaving the screen. The model only chooses among options the rules engine built. Confirm records the agent's decision; it never books a flight."

## Changes to the AI's output

<!-- PLACEHOLDER: the author writes one or two lines here. -->
**PLACEHOLDER:** to be written by the author.

## Running locally

1. Copy `.env.example` to `.env` and fill it in on your machine. Never commit `.env`.
2. Create the confirmations table once in Supabase: run `supabase/rebooking_confirmation.sql` in the SQL editor.
3. `cd web && npm install` (once).
4. From the repo root: `python run_dev.py`. It starts the API on port 8000 and the Vite page on port 5173; Ctrl+C stops both.
5. Open http://localhost:5173.

Alternatively `cd web && npm run build`, then `python server.py`, and open http://localhost:8000 (the server serves `web/dist`).

The page loads the waiting list once when it opens; the Refresh button loads it again. There is no polling. The browser only talks to the local server; all Supabase and OpenRouter calls happen in Python, and no key is ever sent to the browser.

How the page works:

- One row per booking still waiting (no row in the confirmations table), newest `cancellation_time` first. Each row shows exactly one suggestion and its status: `ready_to_confirm` (one flight), `split_party_confirm` (`(n-1)` together plus 1 on another flight) or `no_option_found`.
- Suggestions are worked out in the background, newest first, two at a time, and kept in memory for the life of the server, so Refresh and opening a row do not call the model again. The list waits at most `OPENROUTER_TIMEOUT` seconds; a suggestion still pending then shows the rules option labelled "Model unavailable, rules suggestion", and that is what stays on screen. Restarting the server clears the cache.
- Opening a row shows each leg (flight, departure, open seats, largest block of seats side by side, passengers assigned, delayed and weather-risk badges), the waiver answer, and the model's reason. Times are shown exactly as stored in Supabase.
- Confirm re-checks the suggestion against current seats. If the seats have gone, it answers 409 and the row is refreshed with a new suggestion. Otherwise it inserts one row in `rebooking_confirmation` (`booking_id` is the primary key, so a booking cannot be confirmed twice) and the row leaves the list. Confirm records the agent's decision; the booking is made in Southwest's systems.

## Timing log

The clock for an itinerary starts when the agent first opens it on the page and stops at Confirm. The confirmation row stores `opened_at`, `confirmed_at` and `elapsed_seconds`. For the timed run:

```
python -m timing_report
```

prints one line per confirmed itinerary (`booking_id  mm:ss`), the average, and flags an average of 7 minutes or more or any itinerary over 9 minutes. Do not average by hand.

`opened_at` is held in the server's memory until Confirm, so **do not restart the server in the middle of a timed run**. A booking confirmed without being opened is listed as not timed.

## Rules

- A valid flight matches the booking route, is `scheduled` or `delayed`, has complete data, has at least one open seat, has `open_seats_adjacent_max <= open_seats_total`, and departs at or after the earliest acceptable time.
- If any valid flight has enough adjacent seats for the whole party, only single-flight options are returned and there is no split. Open seats total is not seats together. A later flight with enough seats together counts as a single flight, not a split.
- Otherwise the options are `(party_size - 1)` adjacent seats on one flight plus 1 seat on a different flight (3 + 1 for a party of 4, never 2 + 2).
- For `waiver_eligible = true`, a flight must also depart 18 to 23 Nov 2026 inclusive. For `waiver_eligible = false` the bulletin is silent on the window, so only the rules above apply (an open question in `SPEC.md`).
- Seats already confirmed on the page are subtracted from the Supabase counts first (`effective_flights` in `suggest_rebooking.py`), so the same seats are never offered twice.
- If no option exists the result is `NO SUGGESTION` (`no_option_found`), with counts of why.
- Each leg shows its status (`delayed`) and `weather_risk_flag`.
- Every split result has a warning to confirm that no child travels without an adult. The service has no party-composition data, so it cannot check this itself.
- `agent_confirmation_required` is always `true`.

The full rules and what is not implemented are in [`SPEC.md`](SPEC.md) (see its scope note and open questions).

## Setup

1. Copy `.env.example` to `.env` and fill it in. Never commit `.env`.
2. Run `python -m suggest_rebooking --booking-id BKG-10023 --json` (`--booking-id` is required). The CLI also reads the confirmations table, so seats already confirmed on the page are not offered again.
3. Run the tests with `python -m unittest discover -s tests`.

Environment variables (names only; values live in `.env` on the server):

- `SUPABASE_URL`
- `SUPABASE_KEY` (must be allowed to read the two booking tables and to read and insert into the confirmations table)
- `CANCELLED_BOOKINGS_TABLE` (default `cancelled_booking`)
- `OPEN_SEATS_TABLE` (default `open_booking`)
- `CONFIRMATIONS_TABLE` (default `rebooking_confirmation`)
- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL` (required for the model step, no default)
- `OPENROUTER_TIMEOUT` (optional, default `15`)
- `PORT` (optional, default `8000`)

Data comes only from Supabase, in pages of 1000 rows. A failed query stops with an error that names the problem. Rows missing a required value are skipped. There is no CSV or local fallback.

Columns read by the code:

- `cancelled_booking`: `booking_id`, `party_size`, `origin_airport`, `destination_airport`, `earliest_acceptable_departure`, `cancellation_time`, `waiver_eligible` (all required), plus `lead_passenger_name` and `fare_class` (shown to the agent, optional)
- `open_booking`: `flight_no`, `origin_airport`, `destination_airport`, `departure_datetime`, `open_seats_total`, `open_seats_adjacent_max`, `flight_status`, `weather_risk_flag`
- `rebooking_confirmation` (written by the page): see `supabase/rebooking_confirmation.sql`

## Model step

The rules engine builds every valid option, best first, each with an integer id. With no options, the model is not called. Otherwise the model receives the booking facts (booking id, party size, origin, destination, earliest departure) and the options, each leg with its passenger count, and never the passenger name or any other field, with a fixed prompt in `openrouter_client.py`. It prefers the option where the whole party leaves soonest, and among options within 6 hours of each other, one without delayed or weather-risk legs. It replies `{"option_id": <int>, "reason": "<short>"}`.

The only check is that the id is an integer from the list, since the model can only choose what the rules built. A model pick has `source: "model"`. A timeout, HTTP error, bad JSON or unknown id returns the first rules option as `source: "rules_fallback"` with a `fallback_note`. Without an OpenRouter key and model, the rules option is returned the same way.

## Key prompt

This is `BUILD_PROMPT.md`, the brief the service was built from. (The page was built from `docs/PAGE_PROMPT.md`; see "Claude Code instruction" above.)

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

Rules output with OpenRouter not configured (the CLI prints the same JSON):

```json
{"agent_confirmation_required": true, "booking_id": "BKG-10023", "fallback_note": "OpenRouter is not configured", "legs": [{"departure": "2026-11-19T07:20:00+00:00", "flight_no": "WN1046", "open_seats_adjacent_max": 3, "open_seats_total": 3, "passengers": 3, "status": "scheduled", "weather_risk_flag": false}, {"departure": "2026-11-18T14:50:00+00:00", "flight_no": "WN1020", "open_seats_adjacent_max": 2, "open_seats_total": 6, "passengers": 1, "status": "scheduled", "weather_risk_flag": false}], "reason": "No single flight has enough adjacent seats; the party is split across two different flights.", "result": "SPLIT PARTY", "source": "rules_fallback", "suggestion_status": "split_party_confirm", "warnings": ["Split party: the customer must agree. Confirm that no child travels without an adult before offering this; the service does not know who is a child."]}
```

With the model enabled, any listed 3 + 1 option is acceptable, for example WN1140 + WN1020.

## Testing

All tests run offline with mocked HTTP; nothing calls Supabase or OpenRouter.

- Python: `python -m unittest discover -s tests`
  - `tests/test_rebooking.py`: rules, model step, OpenRouter client (including that the payload never carries the passenger name).
  - `tests/test_loader.py`: Supabase parsing and paging.
  - `tests/test_server.py`: waiting list order, one suggestion per row, BKG-10023 as 3 on WN1046 + 1 on WN1020, rule invariants, Confirm (twice, and seats already used gives 409), timing, and HTTP responses with no keys.
  - `tests/test_tools.py`: the secrets check over the repository, loader error messages, and `timing_report`.
- React: `cd web && npm test` (vitest + Testing Library, `fetch` mocked).
- Secrets check on its own: `python scripts/check_no_secrets.py`.

Not verified against live services: Supabase reads and the confirmations insert, OpenRouter connectivity, and the chosen model's real replies.
