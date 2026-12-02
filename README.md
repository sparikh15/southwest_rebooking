# Southwest storm rebooking

A page for contact-center agents rebooking customers whose flights were cancelled by the November 2026 Denver storm. Each cancelled booking still waiting gets exactly one suggested rebooking. The agent checks it on the same screen and clicks Confirm. Confirm records the agent's decision; it never books a flight.

- A **rules engine** builds every valid option from Supabase data (route, status, earliest departure, waiver window, seats side by side, seats already confirmed).
- A **model** (OpenRouter) only picks one of those options. When it can't, the first rules option is shown, labelled.
- Everything runs on `localhost`. All Supabase and OpenRouter calls happen in Python; the browser never holds a key.

| Read | For |
|---|---|
| [SPEC.md](SPEC.md) | Product requirements from the fare bulletin and the call study, and their acceptance status |
| [docs/RULES.md](docs/RULES.md) | Each rule as implemented, its code and its tests, with a worked example |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Why things were built this way, and what was rejected |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Modules, HTTP API, data, suggestion lifecycle, failure modes |

## Minutes readout

<!-- PLACEHOLDER: replace with the Google Doc link (anyone with the link can view). -->
**PLACEHOLDER:** link to the minutes readout Google Doc goes here.

## Screenshot

BKG-10023, the family of four, suggested as `split_party_confirm`: 3 together on WN1046 and 1 on WN1020.

![BKG-10023 split_party_confirm](docs/BKG-10023_split.png)

## Running locally

Requirements: Python 3.9 or later (standard library only) and Node.js 18 or later.

1. Copy `.env.example` to `.env` and fill it in. Never commit `.env`.
2. In the Supabase SQL Editor, run [supabase/rebooking_confirmation.sql](supabase/rebooking_confirmation.sql). It is safe to run again; it also adds columns to a table created by an earlier version.
3. Install the page's dependencies once: `cd web && npm install`
4. From the repository root: `python run_dev.py`
5. Open http://localhost:5173. Ctrl+C in the terminal stops both servers.

To serve the built page from Python instead: `cd web && npm run build`, then `python server.py`, and open http://localhost:8000.

One booking from the command line: `python -m suggest_rebooking --booking-id BKG-10023 --json`.

## Environment

Names only; values live in `.env` on the server.

| Variable | Required | Default | Notes |
|---|---|---|---|
| `SUPABASE_URL` | yes | | |
| `SUPABASE_KEY` | yes | | Use the secret (server) key: it must read both booking tables and read and insert confirmations. A publishable key with row-level security returns empty lists. |
| `CANCELLED_BOOKINGS_TABLE` | no | `cancelled_booking` | |
| `OPEN_SEATS_TABLE` | no | `open_booking` | |
| `CONFIRMATIONS_TABLE` | no | `rebooking_confirmation` | |
| `OPENROUTER_API_KEY` | for the model | | Without it, every row shows the labelled rules option. |
| `OPENROUTER_MODEL` | for the model | | A chat model, for example `nvidia/nemotron-3.5-lightning:free` (see D14 in DECISIONS.md). |
| `OPENROUTER_TIMEOUT` | no | `15` | Seconds per model call, and the longest the first list load waits. `30` suits free models. |
| `PORT` | no | `8000` | API port; `run_dev.py` passes it to the Vite proxy. |

## Rules

The rules are in [SPEC.md](SPEC.md) (requirements) and [docs/RULES.md](docs/RULES.md) (implementation, rule by rule). In short:

1. A valid flight has the booking's route, is scheduled or delayed, departs at or after the earliest acceptable time, has consistent seat data and at least one open seat. For waiver-eligible bookings it also departs 18 to 23 Nov 2026.
2. Seats already confirmed on the page are subtracted from the Supabase counts first.
3. If any valid flight has the whole party's seats side by side, the suggestion is one flight (`ready_to_confirm`).
4. Otherwise `n-1` side by side on one flight plus 1 on a different flight (`split_party_confirm`; 3 + 1 for a party of 4, never 2 + 2), with a warning to confirm no child travels without an adult.
5. If neither exists, `no_option_found`: the row says why, Confirm is disabled, and the agent asks a lead or hands off to Revenue Management.
6. Before Confirm the panel shows what will be recorded: the `STORM WAIVER DEN NOV26 <confirmation>` line for waiver-eligible bookings and, for a split, a note per flight pointing to the rest of the party. Confirm stores exactly that text.

## Timing log

The clock for an itinerary starts when the agent first opens it and stops at Confirm. The confirmation row stores `opened_at`, `confirmed_at` and `elapsed_seconds`. After the timed run:

```
python -m timing_report
```

It prints one line per confirmed itinerary (`booking_id  mm:ss`) and the average, and flags an average of 7 minutes or more or any itinerary over 9 minutes. Do not average by hand.

`opened_at` is held in the server's memory until Confirm, so **do not restart the server during a timed run**. Open each itinerary before confirming it; one confirmed without being opened is listed as not timed.

## Testing

Everything runs offline with mocked HTTP:

```
python -m unittest discover -s tests       # 65 Python tests
cd web && npm test                          # 10 React tests
python scripts/check_no_secrets.py         # also run by the Python tests
```

| Test file | Covers |
|---|---|
| `tests/test_rebooking.py` | Rules R1 to R5 and R7 to R9, the OpenRouter client and payload, the CLI |
| `tests/test_service.py` | Waiting list, one suggestion per row, BKG-10023, random rule invariants, R6, Confirm, timing |
| `tests/test_server.py` | HTTP routes and status codes; no key or passenger name outside its field |
| `tests/test_loader.py` | Supabase parsing, paging, errors without URLs, duplicate inserts, missing table |
| `tests/test_documentation.py` | Documentation line and split notes: shown, stored, never a name |
| `tests/test_config.py` | Settings from environment and `.env` |
| `tests/test_secrets.py`, `tests/test_timing_report.py` | The two scripts |
| `web/src/App.test.jsx` | Rows, split panel with recorded text, no-option panel, Confirm, 409, load error and Retry, Refresh, no polling |

Not covered by automated tests: live Supabase, live OpenRouter, and Windows process handling in `run_dev.py`.

## Repository layout

```
config.py  http_errors.py              settings; safe error text
suggest_rebooking.py                   rules and the one suggestion (also the CLI)
openrouter_client.py                   model step
documentation.py                       documentation line and split notes
supabase_loader.py                     Supabase reads and inserts
rebooking_service.py  server.py        page backend: logic, then HTTP
timing_report.py  run_dev.py           tools
scripts/check_no_secrets.py
supabase/rebooking_confirmation.sql
tests/                                 Python tests (shared data in tests/fixtures.py)
web/                                   React page (Vite)
docs/                                  RULES, DECISIONS, ARCHITECTURE, and the two build prompts
```

## Claude Code instruction

The page was built from [docs/PAGE_PROMPT.md](docs/PAGE_PROMPT.md); the original service from [docs/BUILD_PROMPT.md](docs/BUILD_PROMPT.md). The key instruction:

> "Build one React page where a contact-center agent sees every cancelled booking still waiting, newest cancellation first, with exactly one model-suggested rebooking per row, and can check the flight, seats, departure time and waiver status and click Confirm without leaving the screen. The model only chooses among options the rules engine built. Confirm records the agent's decision; it never books a flight."

## Changes to the AI's output

<!-- PLACEHOLDER: the author writes one or two lines here. -->
**PLACEHOLDER:** to be written by the author.
