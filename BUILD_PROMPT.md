Build a service that suggests replacement flights for a cancelled booking.
It only suggests. The agent confirms; the service never books or holds seats.

DATA
Use only Supabase booking and flight rows. Never invent a flight.
If a query fails, stop with a clear error; do not use cached or guessed data.

VALID FLIGHT
Match the booking origin and destination, use scheduled or delayed status only,
require complete data, require adjacent seats not to exceed total seats, and
depart at or after the earliest acceptable departure.

RULES
1. If one valid flight has adjacent seats for the whole party, return only
   single-flight options. Open seats total is not seats together.
2. Otherwise, return split options of party_size - 1 adjacent seats on one
   flight plus 1 seat on a different valid flight.
3. For a party of 4, split options are 3 + 1, never 2 + 2.
4. If no option exists, return NO SUGGESTION.
5. Flag delayed flights and weather risk.

MODEL CONTRACT
The rules engine supplies all valid options in the request.
Return JSON only in this shape:
{"option_id": <int>, "reason": "<short>"}
Choose only one of the supplied option IDs. The code performs the only validation.
Send no passenger names or other PII.