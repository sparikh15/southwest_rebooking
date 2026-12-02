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