"""Suggest replacement flights for a cancelled booking. Suggests only: it never books or holds seats."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Optional, Sequence

USABLE_STATUSES = {"scheduled", "delayed"}  # a cancelled flight is never usable
WAIVER_WINDOW = (date(2026, 11, 18), date(2026, 11, 23))  # bulletin 2.1, inclusive; waiver-eligible bookings only
SPLIT_WARNING = ("Split party: the customer must agree. Confirm that no child travels without an adult "
                 "before offering this; the service does not know who is a child.")

# suggestion_status values shown on the agent page
STATUS_BY_RESULT = {"SINGLE FLIGHT": "ready_to_confirm", "SPLIT PARTY": "split_party_confirm",
                    "NO SUGGESTION": "no_option_found"}


@dataclass(frozen=True)
class Booking:
    booking_id: str
    party_size: int
    origin_airport: str
    destination_airport: str
    earliest_acceptable_departure: datetime
    lead_passenger_name: str = ""          # shown to the agent only; never sent to the model
    cancellation_time: Optional[datetime] = None
    waiver_eligible: bool = False
    fare_class: str = ""
    earliest_text: str = ""                # values exactly as stored in Supabase, for display
    cancellation_text: str = ""


@dataclass(frozen=True)
class Flight:
    flight_no: str
    origin_airport: str
    destination_airport: str
    departure_datetime: datetime
    open_seats_total: int
    open_seats_adjacent_max: int  # largest block of seats together
    flight_status: str
    weather_risk_flag: bool
    departure_text: str = ""      # exactly as stored in Supabase, for display


def in_waiver_window(when: datetime) -> bool:
    return WAIVER_WINDOW[0] <= when.date() <= WAIVER_WINDOW[1]


def rejection_reason(booking: Booking, flight: Flight) -> Optional[str]:
    """Why a flight cannot be used for this booking, or None if it is valid."""
    if flight.origin_airport != booking.origin_airport or flight.destination_airport != booking.destination_airport:
        return "other_route"
    if flight.flight_status not in USABLE_STATUSES:
        return "cancelled"
    if flight.departure_datetime < booking.earliest_acceptable_departure:
        return "before_earliest"
    if booking.waiver_eligible and not in_waiver_window(flight.departure_datetime):
        return "outside_waiver_window"
    if not 0 <= flight.open_seats_adjacent_max <= flight.open_seats_total:
        return "inconsistent_seat_data"
    if flight.open_seats_total <= 0:
        return "no_open_seats"
    return None


def flight_is_valid(booking: Booking, flight: Flight) -> bool:
    return rejection_reason(booking, flight) is None


def leg_for(flight: Flight, passengers: int) -> dict[str, Any]:
    return {
        "flight_no": flight.flight_no,
        "passengers": passengers,
        "departure": flight.departure_datetime.isoformat(),
        "open_seats_total": flight.open_seats_total,
        "open_seats_adjacent_max": flight.open_seats_adjacent_max,
        "status": flight.flight_status,
        "weather_risk_flag": flight.weather_risk_flag,
    }


def valid_options(booking: Booking, flights: Iterable[Flight]) -> list[dict[str, Any]]:
    """Every option the rules allow, best first, each with an integer id.

    If any valid flight seats the whole party together, only single-flight options are returned.
    Otherwise: (party - 1) seats together on one flight plus 1 seat on a different flight.
    """
    size = booking.party_size
    if size < 1:
        return []
    candidates = sorted((f for f in flights if flight_is_valid(booking, f)),
                        key=lambda f: (f.departure_datetime, f.flight_no))

    singles = [f for f in candidates if f.open_seats_adjacent_max >= size]
    if singles:
        return [{"id": i, "type": "SINGLE FLIGHT", "legs": [leg_for(f, size)]}
                for i, f in enumerate(singles, 1)]
    if size < 2:
        return []

    group = size - 1
    # Valid flights all have at least 1 open seat, so any different flight can take the last passenger.
    pairs = [(a, b) for a in candidates if a.open_seats_adjacent_max >= group
             for b in candidates if b.flight_no != a.flight_no]
    pairs.sort(key=lambda p: (max(p[0].departure_datetime, p[1].departure_datetime),
                              p[0].departure_datetime, p[1].departure_datetime,
                              p[0].flight_no, p[1].flight_no))
    return [{"id": i, "type": "SPLIT PARTY", "legs": [leg_for(a, group), leg_for(b, 1)]}
            for i, (a, b) in enumerate(pairs, 1)]


def why_no_option(booking: Booking, flights: Iterable[Flight]) -> dict[str, int]:
    """Short counts explaining an empty option list (flights on the booking's route only)."""
    counts = Counter(rejection_reason(booking, f) for f in flights)
    counts.pop("other_route", None)
    valid = [f for f in flights if flight_is_valid(booking, f)]
    return {
        "flights_on_route": sum(counts.values()),
        "cancelled": counts["cancelled"],
        "before_earliest": counts["before_earliest"],
        "outside_waiver_window": counts["outside_waiver_window"],
        "no_open_seats": counts["no_open_seats"],
        "inconsistent_seat_data": counts["inconsistent_seat_data"],
        "valid_but_too_few_seats_together": counts[None],
        "largest_block_side_by_side": max((f.open_seats_adjacent_max for f in valid), default=0),
    }


def effective_flights(flights: Iterable[Flight], confirmations: Iterable[Mapping[str, Any]]) -> list[Flight]:
    """Supabase seat counts minus the passengers already confirmed on each flight.

    Supabase open-seat counts are assumed NOT to be updated when an agent confirms, so every leg in
    the confirmations table is subtracted here so the same seats are never used twice:
      open_seats_total        -= passengers
      open_seats_adjacent_max  = max(0, open_seats_adjacent_max - passengers)   (conservative)
    A leg matches a flight on flight_no and departure time. Counts never go below zero.
    """
    used: Counter = Counter()
    for row in confirmations:
        legs = row.get("legs") or []
        if isinstance(legs, str):
            legs = json.loads(legs)
        for leg in legs:
            used[(leg.get("flight_no"), _parse_iso(leg.get("departure")))] += int(leg.get("passengers") or 0)
    result = []
    for f in flights:
        taken = used.get((f.flight_no, f.departure_datetime), 0)
        if taken:
            f = replace(f, open_seats_total=max(0, f.open_seats_total - taken),
                        open_seats_adjacent_max=max(0, f.open_seats_adjacent_max - taken))
        result.append(f)
    return result


def _parse_iso(text: Any) -> Optional[datetime]:
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def build_result(booking: Booking, option: dict[str, Any], reason: str, source: str) -> dict[str, Any]:
    return {
        "booking_id": booking.booking_id,
        "result": option["type"],
        "suggestion_status": STATUS_BY_RESULT[option["type"]],
        "legs": option["legs"],
        "reason": reason,
        "warnings": [SPLIT_WARNING] if option["type"] == "SPLIT PARTY" else [],
        "agent_confirmation_required": True,
        "source": source,
    }


def suggest(booking: Booking, flights: Iterable[Flight], model_client: Any = None) -> dict[str, Any]:
    """The one suggestion for a booking.

    The rules build every valid option. With none, the result is NO SUGGESTION and the model is never
    called. Otherwise the model chooses one option id; any problem (not configured, timeout, HTTP
    error, bad JSON, unknown id) returns the first rules option as source "rules_fallback".
    """
    flights = list(flights)
    options = valid_options(booking, flights)
    if not options:
        return {"booking_id": booking.booking_id, "result": "NO SUGGESTION",
                "suggestion_status": "no_option_found", "legs": [],
                "reason": "No valid single-flight or split-party option is available.",
                "rejections": why_no_option(booking, flights),
                "warnings": [], "agent_confirmation_required": True, "source": "rules"}

    first = options[0]
    rules_reason = ("A single flight has adjacent seats for the whole party."
                    if first["type"] == "SINGLE FLIGHT" else
                    "No single flight has enough adjacent seats; the party is split across two different flights.")
    if model_client is None:
        return {**build_result(booking, first, rules_reason, "rules_fallback"),
                "fallback_note": "OpenRouter is not configured"}
    try:
        pick = model_client(booking, options)
        option_id = pick.get("option_id") if isinstance(pick, Mapping) else None
        # type check: JSON true/1.0 would otherwise compare equal to 1
        selected = next((o for o in options if type(option_id) is int and o["id"] == option_id), None)
        if selected is None:
            raise ValueError("no listed option_id in the reply")
        reason = str(pick.get("reason") or "Model-selected valid option.")[:300]
        return build_result(booking, selected, reason, "model")
    except Exception as exc:  # deliberate: any model problem falls back to the rules
        return {**build_result(booking, first, rules_reason, "rules_fallback"),
                "fallback_note": f"Model unavailable or invalid: {_short(exc)}"}


def _short(exc: Exception) -> str:
    """The error's own message (ours never contain keys or URLs), else its type."""
    text = str(exc).replace("OpenRouter call failed: ", "").strip()
    return text[:150] if text else type(exc).__name__


def _fail(message: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"error": message}))
    else:
        print(message, file=sys.stderr)
    return 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Suggest rebooking options for one cancelled booking")
    parser.add_argument("--booking-id", required=True)
    parser.add_argument("--json", action="store_true", help="compact JSON output")
    args = parser.parse_args(argv)

    try:
        from supabase_loader import SupabaseSource
        source = SupabaseSource.from_env()
        bookings, flights = source.load()
        flights = effective_flights(flights, source.load_confirmations())
    except Exception as exc:  # messages from the loader never contain keys or URLs
        return _fail(f"Unable to load booking data: {exc}", args.json)

    booking = next((b for b in bookings if b.booking_id == args.booking_id), None)
    if booking is None:
        return _fail(f"Booking {args.booking_id} not found", args.json)

    from openrouter_client import model_client_from_env
    result = suggest(booking, flights, model_client_from_env())
    print(json.dumps(result, sort_keys=True) if args.json else json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
