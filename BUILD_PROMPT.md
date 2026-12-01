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
- Ask me for the table and column names before coding.

VALID FLIGHT
Same origin and destination as the booking, not cancelled (scheduled or
delayed is allowed), complete data (no null or inconsistent seat values),
and departs at or after earliest_acceptable_departure.

RULES
1. If any one valid flight has enough seats TOGETHER for the whole party
   (open_seats_adjacent_max >= party size), suggest it and stop. No split.
   Open seats total is not seats together.
2. If none does, find a valid flight with at least 3 seats together and a
   DIFFERENT valid flight with at least 1 open seat (for a party of 4: 3 + 1).
   For other party sizes use (n-1) + 1.
3. Return it labelled SPLIT PARTY, say why no single flight fits, and list
   each leg so the agent can confirm it with the passenger.
4. Never use the same seats twice: the two legs are always different
   flights and never exceed a flight's open seats.
5. If no valid option exists, return NO SUGGESTION with the reason.
6. Flag delayed flights and weather risk on the leg.

OPENROUTER MODEL (free model, slug from OPENROUTER_MODEL)
- The rules engine runs first. It is the oracle for which outcome is
  allowed (single, split or none) and the fallback.
- If the oracle says none, do not call the model.
- Otherwise the model picks the flight(s) from the valid candidates and
  returns JSON only. Send no passenger names.
- Code validates the pick: flights exist in the candidate list, outcome type
  matches the oracle (no split when one flight fits), seats together and
  passenger counts add up, the two split legs are different flights, no
  overfilled flight, every flight valid under the rules.
- If the call fails, times out, returns bad JSON or fails validation, return
  the rules result labelled as a fallback.
- Keys come from env vars. Never commit them.

TESTS (offline, mocked)
Keep the rules tests green. Add tests for valid and invalid model picks,
fallback paths, Supabase pagination, timestamptz rows and failed queries.

README (required)
Include this prompt, the rules, config, how the model pick is validated, and
the worked example:
A. Nkemelu, BKG-10023, party of 4, DEN to HOU, earliest 2026-11-18 10:30.
- "All 4 together on WN1020"? No: open seats total (6) is not seats
  together (2).
- Correct: 3 together on WN1046 and 1 on WN1020. Three stay together, the
  fourth gets a real seat after the earliest time, and neither flight is
  overfilled.
State what was and was not tested against live services.