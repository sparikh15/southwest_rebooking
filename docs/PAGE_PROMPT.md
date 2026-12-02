# Prompt for Claude Code (VS Code): agent rebooking page

Save this as `docs/PAGE_PROMPT.md` in the repo, then tell Claude Code:
"Read docs/PAGE_PROMPT.md and follow it. Use plan mode: show me the plan and wait for my OK before you edit anything."

Do not paste real keys into the chat. Keep them only in your local `.env`, and tell Claude Code not to open `.env`.

---

You are extending the repo southwest_rebooking. The Python service (standard library only) stays as the backend. Add a React page for contact-center agents that runs on localhost and shows data read from Supabase through that service. This is an exercise, not production.

FIRST: read every file (suggest_rebooking.py, supabase_loader.py, openrouter_client.py, tests/, README.md, REBOOKING_SPEC.md, BUILD_PROMPT.md, the handoff acceptance criteria if it is in the repo). Do not open .env. Reply with a short plan and wait for my OK. Do not weaken or delete existing tests.

KEY INSTRUCTION (quote this in the README)
"Build one React page where a contact-center agent sees every cancelled booking still waiting, newest cancellation first, with exactly one model-suggested rebooking per row, and can check the flight, seats, departure time and waiver status and click Confirm without leaving the screen. The model only chooses among options the rules engine built. Confirm records the agent's decision; it never books a flight."

## 0. Fix the existing service first (skip any item already done)
- --booking-id is required on the CLI. Never default to the first booking.
- openrouter_client.py uses a short FIXED system prompt in code, not BUILD_PROMPT.md. It tells the model: every option is already valid; choose one option id; prefer the option where the whole party leaves soonest; among options whose latest departures are within 6 hours, prefer no delayed leg and no weather risk; tie goes to the lowest id; reply JSON only {"option_id": <int>, "reason": "<one short sentence>"}. Each leg must carry its passenger count.
- The model's option_id is accepted only if it is a real int (not true or 1.0) matching a listed option. One try/except around the model call: any timeout, HTTP error, bad JSON or unknown id returns the first rules option with source "rules_fallback" and a short fallback_note. Delete the separate retry and re-validation layers.
- Print real error messages on load failure (never keys or URLs).
- Merge suggest() and deterministic_pick() into one function. Remove unused constants and redundant exception types. Compare datetimes, not ISO strings.
- Every SPLIT PARTY result carries a warning: confirm that no child travels without an adult (the service has no party-composition data).
- The model payload keeps only booking facts and options. It never contains lead_passenger_name or any new field. Add a test that fails if the name appears.

## 1. Architecture
- Backend: server.py, standard-library ThreadingHTTPServer, port 8000 (env PORT). It reuses valid_options, the model step, supabase_loader and openrouter_client. No backend web framework.
- Frontend: web/ is Vite + React 18, JavaScript. Dependencies: react, react-dom, vite, @vitejs/plugin-react, vitest, @testing-library/react (plus jsdom). Nothing else: no UI kit, router, state library, CSS framework, CDN or external fonts.
- Vite dev server on 5173 proxies /api to http://localhost:8000, so no CORS. `npm run build` writes web/dist and server.py serves it, so the app also runs on http://localhost:8000.
- The browser never holds a key. No Supabase or OpenRouter value in any VITE_ variable or in web/. All Supabase and OpenRouter calls are server-side.
- Env var NAMES only in docs: SUPABASE_URL, SUPABASE_KEY, CANCELLED_BOOKINGS_TABLE, OPEN_SEATS_TABLE, CONFIRMATIONS_TABLE (default rebooking_confirmation), OPENROUTER_API_KEY, OPENROUTER_MODEL, OPENROUTER_TIMEOUT, PORT. Update .env.example (names only, empty values).
- Endpoints: GET /api/bookings (waiting list, each row with its suggestion), GET /api/bookings/<id> (detail; computes the suggestion if not ready; records the open time), POST /api/bookings/<id>/confirm.
- `python run_dev.py` starts the backend and Vite together and stops both on Ctrl+C. It must work on Windows, macOS and Linux (use sys.executable and shutil.which for npm).

## 2. Data loading (no polling)
- The page loads the waiting list once when it opens (GET /api/bookings, which reads Supabase through the service). No timer, no polling, no auto-refresh.
- One Refresh button repeats the call. After a Confirm, remove that row locally and do not reload.
- If the load fails, show a plain error message with a Retry button. Never a blank page or an endless spinner.
- The server keeps suggestions in memory for the life of the process, so opening a row or pressing Refresh does not call the model again for a booking it already has. Restarting clears them.

## 3. Data
- Extend Booking with lead_passenger_name, cancellation_time, waiver_eligible and fare_class as fields with defaults, so existing tests still pass. Extend the loader to read them. Skip rows missing a required value.
- Add supabase/rebooking_confirmation.sql: booking_id (primary key), suggestion_status, source, legs (jsonb), opened_at, confirmed_at, elapsed_seconds. Add a comment that the server needs a key allowed to insert into it, and that this key stays in .env on the server.
- Waiting list = every booking with no confirmation row, newest cancellation_time first.

## 4. Rules (everything on the page follows SPEC.md)
- Rename REBOOKING_SPEC.md to SPEC.md and fix every reference.
- Keep the rules: single flight if any valid flight has open_seats_adjacent_max >= party size; otherwise (n-1) together on one flight plus 1 on a different flight (3 + 1 for a party of 4, never 2 + 2). A later flight that seats everyone together is a single flight, not a split. Open seats total is not seats together.
- A valid flight: same origin and destination, status scheduled or delayed (never cancelled), complete data, departs at or after earliest_acceptable_departure, open_seats_adjacent_max <= open_seats_total, at least one open seat.
- Travel window: for waiver_eligible = true a flight must depart 18 to 23 Nov 2026 inclusive. For waiver_eligible = false apply only the rules above (the bulletin is silent on the window). Record that as an open question in SPEC.md and update SPEC.md's scope note to match what is now implemented.
- Never use the same seats twice: effective availability = Supabase counts minus passengers already confirmed on that flight in the confirmations table (total -= passengers; adjacent_max = max(0, adjacent_max - passengers), conservative). Assume Supabase counts are NOT updated by confirmations. One documented function.
- suggestion_status: single flight = ready_to_confirm; split = split_party_confirm; no valid option = no_option_found.

## 5. Suggestions
- Per booking: build the options with the rules; if none, status no_option_found and the model is not called. Otherwise the model picks an option id and the rules fall back on any failure. Suggestions are never fixed or sample text.
- Free models are slow and rate limited. Compute in the background, newest first, concurrency 2, cached in memory. A pending row shows "Finding suggestion..." for at most OPENROUTER_TIMEOUT seconds, then shows the rules fallback with a small "Model unavailable, rules suggestion" label. If a row is opened before its suggestion is ready, compute it then.

## 6. The page (React)
Components: App, BookingList, BookingRow, BookingPanel, StatusBadge, ConfirmButton. Plain CSS in one file. Fit 1366x768 with no sideways scroll.

Each list row (one list): booking_id, lead_passenger_name, party_size, origin_airport to destination_airport, earliest_acceptable_departure, exactly ONE suggestion (flight number(s) and departure), its suggestion_status badge, and a Confirm button beside it. Show times exactly as stored in Supabase; do not convert time zones.

Opening a row expands a panel on the same screen with, for each leg: flight_no, departure_datetime, open_seats_total, open_seats_adjacent_max labelled "largest block of seats side by side", passengers assigned, and delayed / weather-risk badges. Also waiver_eligible as Yes or No (Yes: "no fare difference, no change fee"; No: "not covered by the storm waiver; original <fare_class> rules apply, a fare difference may be collected", no amounts), and the model's short reason. An agent never needs another screen, tab or tool before Confirm.

Split case (party of 4 whose best flight has 3 together): status split_party_confirm. The panel says "3 passengers, including <lead passenger>, seated together on <flight_no> (<departure>)" and "1 passenger on <flight_no> departing <departure_datetime>", plus the warning to confirm no child travels without an adult. Never all four on the 3-seat flight. The booking stays in the list until Confirm; a found split never confirms itself.

no_option_found: the row still opens and says plainly "No flight met the rules for this booking", with short counts of why, and tells the agent to ask a lead or hand off to Revenue Management. Confirm is disabled. No empty panel, no spinner.

Confirm: the server re-checks the suggestion against current effective availability and returns 409 with a clear message if the seats are gone (the page then refreshes that row). On success it inserts the confirmation row (booking_id is unique, so a double click cannot confirm twice) and the row leaves the list. Disable the button while the request runs. Show: "Confirm records your decision; the booking is made in Southwest's systems." Never call anything that books a flight.

Accessibility: rows are buttons or role="button" with aria-expanded; badges have text, not colour only; visible focus.

## 7. Timing log (Rosalind's five timed itineraries)
The clock for an itinerary starts when the agent first opens it and stops at Confirm. The server records opened_at on the first open of each booking and, on Confirm, confirmed_at and elapsed_seconds on the confirmation row. Add `python -m timing_report`: one line per confirmed itinerary (booking_id, mm:ss), then the average, flagging if the average is 7 minutes or more or any itinerary is over 9 minutes. No hand averaging anywhere else. Note in the README that opened_at is held in memory until Confirm, so the server must not be restarted mid-run.

## 8. README (add; keep existing sections)
- Link to the minutes readout Google Doc (anyone with the link): a clearly marked PLACEHOLDER for me. Do not invent a URL.
- Screenshot of the page with the family of four's suggestion confirmed and labelled split_party_confirm: create docs/ and a placeholder. I will capture it from a real run. Do not fabricate an image.
- Running locally: `npm install` in web/, then `python run_dev.py`, open http://localhost:5173.
- Environment values: names only.
- Rules: pointer to SPEC.md.
- Claude Code instruction: the KEY INSTRUCTION above, quoted. Not a transcript.
- Changes to the AI's output: a marked section for me to write one or two lines. Do NOT write these yourself.

## 9. Secrets
- .env is in .gitignore and untracked (`git rm --cached .env`). Also ignore web/node_modules, web/dist and web/.env*.
- Add scripts/check_no_secrets.py and run it as a unit test. It scans `git ls-files` for: tokens matching eyJ[A-Za-z0-9_-]{20,}, sk-or- followed by 10+ key characters, a non-empty value after SUPABASE_KEY= or OPENROUTER_API_KEY=, and any VITE_ variable naming a key. Never print a matched value. Never put a key or URL in an error message or API response.
- In your final reply, remind me that any key committed earlier must be rotated and purged from git history. You cannot do that part.

## 10. Tests (offline, mocked; keep all existing Python tests green)
Python:
- the list is newest cancellation first and excludes confirmed bookings;
- every row has exactly one suggestion with a valid status;
- BKG-10023 (party of 4, DEN to HOU, earliest 2026-11-18 10:30) is split_party_confirm: 3 on WN1046 including the lead passenger, 1 on WN1020;
- no suggestion starts before earliest_acceptable_departure, is cancelled, has fewer open seats than the passengers assigned to it, or breaks the 18 to 23 Nov window for waiver-eligible bookings;
- Confirm removes the booking; a second Confirm is rejected; confirming seats already used returns 409;
- opened_at is kept from the first open, and elapsed_seconds is computed from it;
- API responses and the model payload contain no keys and no passenger name.

React (vitest + Testing Library, fetch mocked):
- rows show every required field and exactly one suggestion;
- opening a split row shows both flights with their times, and the "3 passengers, including ..." text;
- no_option_found opens with the plain message and Confirm disabled;
- Confirm removes the row without reloading;
- a failed load shows the error and Retry, and Retry reloads;
- Refresh reloads the list.

## 11. Do not
Add a backend web framework, UI kit, router, state library, demo mode, fixed or sample suggestions, browser-side Supabase or OpenRouter calls, polling, auto-confirm, or any call that books a flight.

## When finished, reply with
Files changed; how to start it; what you could not verify live (Supabase, OpenRouter, the confirmations table, the real model's replies); the README items I still have to fill in; and the key-rotation reminder.
