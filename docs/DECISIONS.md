# Decision log

Each entry records a choice made while building this exercise, what it costs, and what was rejected. Rules themselves are in [RULES.md](RULES.md); the shape of the system is in [ARCHITECTURE.md](ARCHITECTURE.md).

## D1. The rules engine decides; the model only picks

**Decision.** The rules build every valid option (R1 to R6). The model receives those options and returns one option id. It cannot add, edit or remove an option, and its id is checked to be a real integer from the list (R8).

**Why.** Seat counts, dates and the waiver window must be exact and testable. A model that only chooses cannot produce an invalid flight, so nothing else about its reply needs validating.

**Cost.** The model adds little beyond a reason sentence and tie-breaking; in every test so far it picked rules option 1.

## D2. Fixed prompt, minimal payload

**Decision.** The system prompt is a constant in `openrouter_client.py`; `docs/BUILD_PROMPT.md` is never read at runtime. The payload is five booking facts plus the options (`model_payload`). Passenger names and the newer booking fields are never sent; a test fails if they appear.

**Why.** A prompt read from a file can drift without a code review, and personal data has no bearing on which flight to pick.

## D3. When the model fails, show rules option 1, labelled

**Decision.** Any model failure returns rules option 1 with `source: "rules_fallback"` and the real reason in `fallback_note`. The page labels it "Model unavailable, rules suggestion".

**Rejected.** A "needs agent review" row with no flight. The fallback is not invented: it is the same rules-validated option the model chooses from. A row with no flight would give Confirm nothing to record and send the agent to another screen, which the spec forbids.

## D4. Suggestions are computed in the background, bounded by a timeout, and kept

**Decision.** On a list load the server queues every booking without a suggestion, newest first, two model calls at a time. It waits at most `OPENROUTER_TIMEOUT` seconds; any row still pending gets the labelled rules option (D3). Suggestions are cached in memory for the life of the process, so Refresh and opening a row never call the model again for that booking. Opening a booking that is still queued computes it immediately.

**Why.** Free models take 10 to 30 seconds per call and are rate limited. The agent must never wait on an endless spinner, and a row must not change under an agent who is reading it.

**Cost.** With 140 bookings, only the first few rows get a model pick on the first load; the rest show the labelled rules option until the server restarts. On OpenRouter's free tier the daily request cap would limit coverage anyway.

**Considered, not built.** Let background calls continue after the timeout so a later Refresh upgrades labelled rows, while keeping anything an agent has opened. Easy to add if model coverage matters more than stable rows.

## D5. No polling

**Decision.** The page loads the list once, then only when the agent presses Refresh or Retry. After Confirm the row is removed locally without reloading.

**Why.** Requirement, and it keeps Supabase and model usage proportional to what agents actually do.

## D6. Count seats already confirmed (effective availability)

**Decision.** Supabase seat counts are assumed not to change on Confirm. The server subtracts every confirmed leg before applying any rule (R6), and from the side-by-side block as well as the total.

**Why.** Without it, two agents could be offered and confirm the same three seats. Subtracting from the side-by-side block is conservative: the real block may be larger, but the tool never claims seats together that might not exist.

**Risk.** If another system starts updating the counts, seats will be subtracted twice. Recorded as an open question in SPEC.md.

## D7. Confirm records a decision, is checked, and cannot repeat

**Decision.** Confirm reloads data, re-applies R6, and accepts only if the legs shown are still a valid option; otherwise 409 `seats_gone` and the page refreshes that row. The confirmation row's primary key is `booking_id`, so a double click or a second agent gets 409 `already_confirmed`. One confirm runs at a time on a server, so two agents on the same server cannot take the same seats in the gap between check and insert.

**Why.** "Confirm records the agent's decision; it never books a flight." The booking itself is made in Southwest's systems.

**Limit.** The single-confirm lock is per process. Several server processes would need a database-side check (for example a seat ledger with a constraint).

## D8. The waiver window applies only to waiver-eligible bookings

**Decision.** F1 (18 to 23 Nov) is applied when `waiver_eligible = true`; non-covered bookings get F2 to F4 only.

**Why.** The bulletin lists F2 to F4 for non-covered bookings and is silent on F1. Applying it would be a guess; recorded as an open question.

## D9. Times are shown exactly as stored

**Decision.** Every time on the page is the string Supabase returned. Rules compare timezone-aware datetimes, never strings, and the waiver window is checked on the UTC date.

**Why.** Requirement ("do not convert time zones"); agents compare against other systems that show the stored value.

## D10. Which booking columns are required

**Decision.** Required: `booking_id`, `party_size`, origin, destination, `earliest_acceptable_departure`, `cancellation_time` (list order), `waiver_eligible` (rules and fare text). Optional: `lead_passenger_name`, `fare_class` (display only). Rows missing a required value are skipped.

**Why.** A booking without its waiver flag would be shown the wrong fare treatment; a missing name only makes the row less friendly.

## D11. Timing is measured by the server, from first open to Confirm

**Decision.** The server records `opened_at` on the first open and writes `opened_at`, `confirmed_at` and `elapsed_seconds` on Confirm. `python -m timing_report` is the only place an average is computed. A booking confirmed without being opened is listed as not timed.

**Cost.** `opened_at` is in memory until Confirm, so restarting the server mid-run loses open times.

## D12. Small, standard stack

**Decision.** Backend: Python standard library only (`ThreadingHTTPServer`, `urllib`). Frontend: Vite + React 18 in JavaScript, plain CSS, Vitest + Testing Library. No backend framework, UI kit, router or state library. The Vite proxy targets `127.0.0.1` rather than `localhost`, because newer Node resolves `localhost` to IPv6 first and the API listens on IPv4.

**Why.** Requirement, and nothing to install for the backend.

## D13. Secrets stay on the server

**Decision.** All Supabase and OpenRouter calls are server-side; no `VITE_` variable holds a key. Errors carry the HTTP status and the service's message but never a URL or key (`http_errors.describe`). `scripts/check_no_secrets.py` runs as a unit test over tracked and untracked, non-ignored files.

**Supabase key.** Use the secret (server) key. A publishable key with row-level security on and no read policy returns empty lists, not an error; that was the cause of an empty page during setup.

**History.** Any key that was ever committed, pasted or shared must be treated as exposed: rotate it and purge it from git history.

## D14. A chat model, chosen by measurement

**Decision.** `OPENROUTER_MODEL=nvidia/nemotron-3.5-lightning:free` with `OPENROUTER_TIMEOUT=30`.

**Why.** The service calls the chat-completions endpoint, so it needs a chat model; "decisions" models (for example `perplexity/pplx-decider-v1.3:free`) are rejected with HTTP 400. Measured with the real prompt on BKG-10023: Nemotron Lightning answered correctly in 13 to 23 s; `baidu/ernie-5.5-flash-preview:free` was faster but its provider returned HTTP 429 on every call; the Gemma 4 free models returned 429. A timeout of 30 s keeps the first page load reasonable; a longer one makes the agent wait longer before anything is shown.

## D15. Reproducible frontend install

**Decision.** `web/package-lock.json` is committed. It was produced with `npm install --before=2026-10-01` because a Babel release published on 2 Dec 2026 depended on versions that were not on the registry.

**Effect.** `npm install` (which follows the lockfile) works without the flag.

## D16. Documentation line and split notes are built by the server and stored with Confirm

**Decision.** The server builds the documentation line and one cross-reference note per split flight, shows them in the panel as read-only text, and stores the same text on the confirmation row (`documentation_line`, `notes`).

**Why.** SPEC 6.2: whoever picks up either flight at the gate needs the rest of the party's flight, departure and size without searching. Building the text on the server and rebuilding it on Confirm means the stored text is exactly what the agent reviewed; the page cannot send something different.

**Choices.** The confirmation number is `booking_id` (no other column exists). Notes name the booking, not the passenger, so names stay in their own field. The note says the agent confirmed the split rather than naming who approved it, because the page has no agent sign-in. The text is not editable on the page; the agent records it in Southwest's systems and can amend it there.

## D17. Compatibility kept on purpose

- `SUPABASE_ANON_KEY` is still read when `SUPABASE_KEY` is empty, for `.env` files written before the rename. It is not documented as a setting.
- `.env` lines in `KEY: value` form are accepted, as the first loader did.
