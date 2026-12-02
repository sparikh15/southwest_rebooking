"""Suggest replacement flights for a cancelled booking. Suggests only: it never books or holds seats."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional, Sequence

USABLE_STATUSES = {"scheduled", "delayed"}  # a cancelled flight is never usable
SPLIT_WARNING = ("Split party: the customer must agree. Confirm that no child travels without an adult "
                 "before offering this; the service does not know who is a child.")


@dataclass(frozen=True)
class Booking:
    booking_id: str
    party_size: int
    origin_airport: str
    destination_airport: str
    earliest_acceptable_departure: datetime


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


def flight_is_valid(booking: Booking, flight: Flight) -> bool:
    return (
        flight.origin_airport == booking.origin_airport
        and flight.destination_airport == booking.destination_airport
        and flight.flight_status in USABLE_STATUSES
        and flight.departure_datetime >= booking.earliest_acceptable_departure
        and 0 <= flight.open_seats_adjacent_max <= flight.open_seats_total
        and flight.open_seats_total > 0
    )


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


def build_result(booking: Booking, option: dict[str, Any], reason: str, source: str) -> dict[str, Any]:
    return {
        "booking_id": booking.booking_id,
        "result": option["type"],
        "legs": option["legs"],
        "reason": reason,
        "warnings": [SPLIT_WARNING] if option["type"] == "SPLIT PARTY" else [],
        "agent_confirmation_required": True,
        "source": source,
    }


def rules_result(booking: Booking, options: list[dict[str, Any]]) -> dict[str, Any]:
    if not options:
        return {"booking_id": booking.booking_id, "result": "NO SUGGESTION", "legs": [],
                "reason": "No valid single-flight or split-party option is available.",
                "warnings": [], "agent_confirmation_required": True, "source": "rules"}
    first = options[0]
    reason = ("A single flight has adjacent seats for the whole party."
              if first["type"] == "SINGLE FLIGHT" else
              "No single flight has enough adjacent seats; the party is split across two different flights.")
    return build_result(booking, first, reason, "rules")


def suggest(booking: Booking, flights: Iterable[Flight]) -> dict[str, Any]:
    """Rules only: the first (earliest) valid option."""
    return rules_result(booking, valid_options(booking, flights))


def suggest_with_model(booking: Booking, flights: Iterable[Flight], model_client: Any = None) -> dict[str, Any]:
    """Let a model choose among the rules' options. Any failure returns the rules result."""
    options = valid_options(booking, flights)
    fallback = rules_result(booking, options)
    if not options:
        return fallback  # nothing to choose from; the model is never called
    if model_client is None:
        return {**fallback, "source": "rules_fallback", "fallback_note": "OpenRouter is not configured"}
    try:
        pick = model_client(booking, options)
        if not isinstance(pick, Mapping):
            raise ValueError("reply is not a JSON object")
        option_id = pick.get("option_id")
        # type check: JSON true/1.0 would otherwise compare equal to 1
        selected = next((o for o in options if type(option_id) is int and o["id"] == option_id), None)
        if selected is None:
            raise ValueError("unknown option_id")
        reason = str(pick.get("reason") or "Model-selected valid option.")[:300]
        return build_result(booking, selected, reason, "model")
    except Exception as exc:  # deliberate: any model problem falls back to the rules
        return {**fallback, "source": "rules_fallback",
                "fallback_note": f"Model unavailable or invalid: {type(exc).__name__}"}


def _fail(message: str, as_json: bool) -> int:
    print(json.dumps({"error": message}) if as_json else message, file=None if as_json else sys.stderr)
    return 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Suggest rebooking options for one cancelled booking")
    parser.add_argument("--booking-id", required=True)
    parser.add_argument("--json", action="store_true", help="compact JSON output")
    args = parser.parse_args(argv)

    try:
        from supabase_loader import create_supabase_config, get_table_names, load_supabase
        url, key = create_supabase_config()
        booking_table, flight_table = get_table_names()
        bookings, flights = load_supabase(url, key, booking_table, flight_table)
    except Exception as exc:
        return _fail(f"Unable to load booking data: {type(exc).__name__}: {exc}", args.json)

    booking = next((b for b in bookings if b.booking_id == args.booking_id), None)
    if booking is None:
        return _fail(f"Booking {args.booking_id} not found", args.json)

    from openrouter_client import create_openrouter_config, pick_with_openrouter
    config = create_openrouter_config()
    model_client = None
    if config:
        api_key, model, timeout = config
        model_client = lambda b, options: pick_with_openrouter(b, options, api_key, model, timeout)

    result = suggest_with_model(booking, flights, model_client)
    print(json.dumps(result, sort_keys=True) if args.json else json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())