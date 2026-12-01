from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional, Sequence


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
    open_seats_adjacent_max: int
    flight_status: str
    weather_risk_flag: bool


def flight_is_valid(booking: Booking, flight: Flight) -> bool:
    if flight.origin_airport != booking.origin_airport:
        return False
    if flight.destination_airport != booking.destination_airport:
        return False
    if flight.flight_status not in {"scheduled", "delayed"}:
        return False
    if flight.departure_datetime < booking.earliest_acceptable_departure:
        return False
    if flight.open_seats_total < 0:
        return False
    if flight.open_seats_adjacent_max < 0:
        return False
    if flight.open_seats_adjacent_max > flight.open_seats_total:
        return False
    return flight.open_seats_total > 0


def valid_flights(booking: Booking, flights: Iterable[Flight]) -> list[Flight]:
    return [flight for flight in flights if flight_is_valid(booking, flight)]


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
    candidates = sorted(valid_flights(booking, flights), key=lambda item: item.departure_datetime)
    singles = [flight for flight in candidates if flight.open_seats_adjacent_max >= booking.party_size]
    if singles:
        options = []
        for option_id, flight in enumerate(singles, 1):
            options.append({"id": option_id, "type": "SINGLE FLIGHT", "legs": [leg_for(flight, booking.party_size)]})
        return options

    if booking.party_size < 2:
        return []

    options = []
    first_count = booking.party_size - 1
    for first in candidates:
        if first.open_seats_adjacent_max < first_count:
            continue
        for second in candidates:
            if second.flight_no == first.flight_no or second.open_seats_total < 1:
                continue
            options.append({"id": len(options) + 1, "type": "SPLIT PARTY", "legs": [leg_for(first, first_count), leg_for(second, 1)]})
    options.sort(key=lambda option: (max(option["legs"][0]["departure"], option["legs"][1]["departure"]),
                                      option["legs"][0]["departure"], option["legs"][1]["departure"]))
    for option_id, option in enumerate(options, 1):
        option["id"] = option_id
    return options


def deterministic_pick(booking: Booking, flights: Iterable[Flight]) -> dict[str, Any]:
    options = valid_options(booking, flights)
    if not options:
        return {"result": "NO SUGGESTION", "legs": [], "reason": "No valid single-flight or split-party option is available.", "booking_id": booking.booking_id, "agent_confirmation_required": True, "source": "rules"}

    option = options[0]
    return {"result": option["type"], "legs": option["legs"],
            "reason": "A single flight has adjacent seats for the whole party." if option["type"] == "SINGLE FLIGHT" else "No single flight has enough adjacent seats; the party is split across two different flights.",
            "booking_id": booking.booking_id, "agent_confirmation_required": True, "source": "rules"}


def suggest(booking: Booking, flights: Iterable[Flight]) -> dict[str, Any]:
    return deterministic_pick(booking, flights)


def suggest_with_model(
    booking: Booking,
    flights: Iterable[Flight],
    model_client: Any = None,
) -> dict[str, Any]:
    flight_list = list(flights)
    options = valid_options(booking, flight_list)
    fallback = deterministic_pick(booking, flight_list)
    if not options:
        return fallback
    if model_client is None:
        fallback["source"] = "rules_fallback"
        fallback["fallback_note"] = "OpenRouter is not configured"
        return fallback

    try:
        pick = model_client(booking, options)
        if not isinstance(pick, Mapping):
            raise ValueError("bad JSON")
        option_id = pick.get("option_id")
        selected = next((option for option in options if option["id"] == option_id), None)
        if selected is None:
            raise ValueError("unknown option_id")
        reason = str(pick.get("reason") or "Model-selected valid option.")
        return {
            "result": selected["type"],
            "legs": selected["legs"],
            "reason": reason,
            "booking_id": booking.booking_id,
            "agent_confirmation_required": True,
            "source": "model",
        }
    except Exception as exc:
        fallback["source"] = "rules_fallback"
        fallback["fallback_note"] = f"Model unavailable or invalid: {type(exc).__name__}"
        return fallback


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Suggest safe storm rebooking options")
    parser.add_argument("--booking-id")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    try:
        from supabase_loader import create_supabase_config, get_table_names, load_supabase
        url, key = create_supabase_config()
        booking_table, flight_table = get_table_names()
        bookings, flights = load_supabase(url, key, booking_table, flight_table)
    except Exception as exc:
        message = f"Unable to load booking data: {type(exc).__name__}"
        if args.json:
            print(json.dumps({"error": message}))
        else:
            print(message, file=sys.stderr)
        return 1

    booking = next((item for item in bookings if item.booking_id == args.booking_id), None) if args.booking_id else (bookings[0] if bookings else None)
    if booking is None:
        message = "Booking not found"
        print(json.dumps({"error": message}) if args.json else message)
        return 1

    try:
        from openrouter_client import create_openrouter_config, pick_with_openrouter
        config = create_openrouter_config()
        if config is None:
            model_client = None
        else:
            api_key, model, timeout = config
            def model_client(booking, options):
                return pick_with_openrouter(booking, options, api_key, model, timeout)
    except Exception:
        model_client = None

    result = suggest_with_model(booking, flights, model_client)
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
