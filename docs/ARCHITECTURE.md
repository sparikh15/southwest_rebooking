# Architecture

```
 Browser (React, web/)            Python server (127.0.0.1:PORT)                    External
 ─────────────────────            ───────────────────────────────                   ────────
 App ── fetch /api/... ──► server.py ──► rebooking_service.py ──► suggest_rebooking.py   (rules)
                           (HTTP only)   (list, open, confirm,    │
                                          cache, timing)          ├─► openrouter_client.py ──► OpenRouter
                                                                  └─► supabase_loader.py  ──► Supabase
```

The browser talks only to the local server. In development Vite serves the page on :5173 and proxies `/api` to the server; after `npm run build` the server also serves `web/dist` itself.

## Modules

| File | Responsibility | Depends on |
|---|---|---|
| `config.py` | `Settings` from environment, then `.env`; keys hidden from `repr` | nothing |
| `suggest_rebooking.py` | Domain types, rules R1 to R10, `suggest()`, the CLI | nothing (CLI imports the rest lazily) |
| `openrouter_client.py` | Fixed prompt, payload, one HTTP call, `model_client(settings)` | config, http_errors, suggest_rebooking |
| `supabase_loader.py` | Row parsing, paged reads, inserts, `SupabaseSource` | config, http_errors, suggest_rebooking |
| `http_errors.py` | Safe one-line reason for a failed HTTP call | nothing |
| `documentation.py` | Documentation line and split notes (R13) | suggest_rebooking |
| `rebooking_service.py` | Waiting list, background suggestions, open times, Confirm (R11, R12) | suggest_rebooking, supabase_loader, documentation |
| `server.py` | Routes, JSON responses, static files, `main()` | rebooking_service, config |
| `timing_report.py` | `python -m timing_report` | config, supabase_loader |
| `run_dev.py` | Starts server and Vite together; Ctrl+C stops both | config |
| `scripts/check_no_secrets.py` | Secret scan, also run as a unit test | nothing |

`rebooking_service.py` has no HTTP and takes its data source and model as arguments, so the tests run it against in-memory fakes.

## HTTP API

All responses are JSON. Errors are `{"error": "<message for the agent>", "code": "<stable code>"}` and never contain a key or URL.

| Method and path | Success | Errors |
|---|---|---|
| `GET /api/bookings` | `200 {"bookings": [Row, ...]}`, newest cancellation first | `502 load_failed`, `503 not_configured` |
| `GET /api/bookings/<id>` | `200 {"booking": Row}`; starts the timing clock on the first open | `404 not_found`, `409 already_confirmed`, `502`, `503` |
| `POST /api/bookings/<id>/confirm` | `200 {"confirmed": true, "booking_id", "confirmed_at", "elapsed_seconds"}` | `409 seats_gone`, `409 already_confirmed`, `409 stale`, `422 no_option`, `502 save_failed` |

Row:

```json
{
  "booking_id": "BKG-10023",
  "lead_passenger_name": "A. Nkemelu",
  "party_size": 4,
  "origin_airport": "DEN",
  "destination_airport": "HOU",
  "earliest_acceptable_departure": "2026-11-18T10:30:00+00:00",
  "cancellation_time": "2026-11-16T08:00:00+00:00",
  "waiver_eligible": true,
  "fare_class": "Wanna Get Away",
  "suggestion": {
    "suggestion_status": "split_party_confirm",
    "source": "model",
    "reason": "Whole party leaves soonest.",
    "fallback_note": null,
    "warnings": ["Split party: the customer must agree. Confirm that no child travels without an adult ..."],
    "rejections": null,
    "legs": [
      {"flight_no": "WN1046", "departure_datetime": "2026-11-19T07:20:00+00:00", "passengers": 3,
       "open_seats_total": 3, "open_seats_adjacent_max": 3, "status": "scheduled", "weather_risk_flag": false},
      {"flight_no": "WN1020", "departure_datetime": "2026-11-18T14:50:00+00:00", "passengers": 1,
       "open_seats_total": 6, "open_seats_adjacent_max": 2, "status": "scheduled", "weather_risk_flag": false}
    ],
    "documentation_line": "STORM WAIVER DEN NOV26 BKG-10023",
    "notes": [
      {"flight_no": "WN1046", "text": "PARTY SPLIT BKG-10023, party of 4. This flight WN1046 ...: 3 passengers including the lead passenger. Rest of party: 1 passenger on WN1020 ..."},
      {"flight_no": "WN1020", "text": "PARTY SPLIT BKG-10023, party of 4. This flight WN1020 ...: 1 passenger. Rest of party: 3 passengers including the lead passenger on WN1046 ..."}
    ]
  }
}
```

`source` is `model`, `rules_fallback` or `rules` (no option). `rejections` is filled only for `no_option_found`. `documentation_line` is null for bookings not covered by the waiver and for `no_option_found`; `notes` is empty unless the suggestion is a split. Times are the strings stored in Supabase.

## Data

| Table | Access | Columns used |
|---|---|---|
| `cancelled_booking` (`CANCELLED_BOOKINGS_TABLE`) | read | `booking_id`, `party_size`, `origin_airport`, `destination_airport`, `earliest_acceptable_departure`, `cancellation_time`, `waiver_eligible` (required); `lead_passenger_name`, `fare_class`, `cancelled_flight_no` (optional) |
| `open_booking` (`OPEN_SEATS_TABLE`) | read | `flight_no`, `origin_airport`, `destination_airport`, `departure_datetime`, `open_seats_total`, `open_seats_adjacent_max`, `flight_status`, `weather_risk_flag` (all required) |
| `rebooking_confirmation` (`CONFIRMATIONS_TABLE`) | read, insert | defined in [supabase/rebooking_confirmation.sql](../supabase/rebooking_confirmation.sql) |

Every request reads all three tables fresh (paged, 1000 rows per page); only suggestions and open times are kept in memory.

## Lifecycle of a suggestion

```
          list load                        ≤ OPENROUTER_TIMEOUT
 (none) ───────────► queued ──► computing ──────────────────────► cached (model or rules_fallback)
                       │                   └─ timeout ──────────► cached (rules option, labelled)
                       └─ agent opens it first ─► computed now ─► cached
 cached ── Confirm OK ─────────────► removed (row leaves the list)
 cached ── Confirm 409 seats_gone ─► removed, recomputed on the next open or list load
```

A result that arrives after its row was given the timeout fallback never replaces what the agent was shown.

## Failure modes

| Failure | What the agent sees |
|---|---|
| Supabase unreachable, bad key, missing table | Error banner with the real reason and a Retry button |
| Publishable key with row-level security | An empty list (see D13 in DECISIONS.md) |
| OpenRouter down, slow, rate limited, bad reply | The rules option, labelled, with the reason in the panel |
| Seats taken by another agent | 409 message on the row; the row refreshes with a new suggestion |
| Double click on Confirm | Button disabled while the request runs; the primary key rejects a second insert |
| Confirmations table created before `documentation_line` and `notes` | Confirm fails with a message to run the migration in the SQL file |
| Server restarted | Suggestions recomputed; open times lost (do not restart during a timed run) |
