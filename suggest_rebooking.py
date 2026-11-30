from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Optional, Sequence

UTC = timezone.utc
WINDOW_START = datetime(2026, 11, 18, tzinfo=UTC)
WINDOW_END = datetime(2026, 11, 23, 23, 59, 59, 999999, tzinfo=UTC)


def parse_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "t", "yes", "1", "scheduled", "delayed"}:
        return True
    if text in {"false", "f", "no", "0", "", "cancelled", "canceled"}:
        return False
    return None


def parse_int(value: Any) -> Optional[int]:
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None


def parse_datetime(value: Any) -> Optional[datetime]:
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, datetime):
        result = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            result = datetime.fromisoformat(text)
        except ValueError:
            return None
    if result.tzinfo is None:
        result = result.replace(tzinfo=UTC)
    return result.astimezone(UTC)


@dataclass(frozen=True)
class Booking:
    booking_id: str
    party_size: int
    origin_airport: str
    destination_airport: str
    earliest_acceptable_departure: datetime
    lead_passenger_name: Optional[str] = None
    cancellation_time: Optional[datetime] = None
    cancelled_flight_no: Optional[str] = None
    fare_class: Optional[str] = None
    fare_paid_usd: Optional[float] = None
    waiver_eligible: Optional[bool] = None
    onward_connection_flight_no: Optional[str] = None
    has_checked_bags: Optional[bool] = None
    needs_wheelchair_assist: Optional[bool] = None
    travels_with_infant: Optional[bool] = None
    loyalty_tier: Optional[str] = None
    hotel_voucher_issued: Optional[bool] = None
    agent_note: Optional[str] = None


@dataclass(frozen=True)
class Flight:
    flight_no: str
    origin_airport: str
    destination_airport: str
    departure_datetime: datetime
    open_seats_total: int
    open_seats_adjacent_max: int
    flight_status: str
    weather_risk_flag: bool = False
    arrival_datetime: Optional[datetime] = None
    aircraft_type: Optional[str] = None
    fare_class_open: Optional[str] = None
    base_fare_usd: Optional[float] = None


def _first(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in row:
            return row[name]
    lower = {str(k).lower(): v for k, v in row.items()}
    for name in names:
        if name.lower() in lower:
            return lower[name.lower()]
    return None


def parse_booking(row: Mapping[str, Any]) -> Optional[Booking]:
    booking_id = _first(row, "booking_id", "Booking ID", "confirmation_number")
    party_size = parse_int(_first(row, "party_size", "party size"))
    origin = _first(row, "origin_airport", "Origin", "origin")
    destination = _first(row, "destination_airport", "Destination", "destination")
    earliest = parse_datetime(_first(row, "earliest_acceptable_departure", "earliest acceptable departure"))
    if not all((booking_id, party_size is not None, origin, destination, earliest)):
        return None

    fare_paid = _first(row, "fare_paid_usd", "fare_paid")
    try:
        fare_paid = float(fare_paid) if fare_paid not in (None, "") else None
    except (TypeError, ValueError):
        fare_paid = None

    return Booking(
        booking_id=str(booking_id).strip(), party_size=party_size,
        origin_airport=str(origin).strip().upper(), destination_airport=str(destination).strip().upper(),
        earliest_acceptable_departure=earliest,
        lead_passenger_name=_text(_first(row, "lead_passenger_name", "passenger_name", "lead passenger")),
        cancellation_time=parse_datetime(_first(row, "cancellation_time", "cancellation time")),
        cancelled_flight_no=_text(_first(row, "cancelled_flight_no", "cancelled flight no")),
        fare_class=_text(_first(row, "fare_class", "fare class")), fare_paid_usd=fare_paid,
        waiver_eligible=parse_bool(_first(row, "waiver_eligible", "waiver eligible")),
        onward_connection_flight_no=_text(_first(row, "onward_connection_flight_no")),
        has_checked_bags=parse_bool(_first(row, "has_checked_bags")),
        needs_wheelchair_assist=parse_bool(_first(row, "needs_wheelchair_assist")),
        travels_with_infant=parse_bool(_first(row, "travels_with_infant")),
        loyalty_tier=_text(_first(row, "loyalty_tier")),
        hotel_voucher_issued=parse_bool(_first(row, "hotel_voucher_issued")),
        agent_note=_text(_first(row, "agent_note")),
    )


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_flight(row: Mapping[str, Any]) -> Optional[Flight]:
    flight_no = _first(row, "flight_no", "Flight No", "flight")
    origin = _first(row, "origin_airport", "Origin", "origin")
    destination = _first(row, "destination_airport", "Destination", "destination")
    departure = parse_datetime(_first(row, "departure_datetime", "departure datetime", "departure"))
    total = parse_int(_first(row, "open_seats_total", "open seats", "open_seats"))
    adjacent = parse_int(_first(row, "open_seats_adjacent_max", "seats together", "open_seats_adjacent"))
    status = _first(row, "flight_status", "status", "flight_status")
    if not all((flight_no, origin, destination, departure, total is not None, adjacent is not None, status)):
        return None

    weather = parse_bool(_first(row, "weather_risk_flag", "weather flag", "weather_risk"))
    base_fare = _first(row, "base_fare_usd", "base fare")
    try:
        base_fare = float(base_fare) if base_fare not in (None, "") else None
    except (TypeError, ValueError):
        base_fare = None

    return Flight(
        flight_no=str(flight_no).strip(), origin_airport=str(origin).strip().upper(),
        destination_airport=str(destination).strip().upper(), departure_datetime=departure,
        open_seats_total=total, open_seats_adjacent_max=adjacent,
        flight_status=str(status).strip().lower(), weather_risk_flag=bool(weather),
        arrival_datetime=parse_datetime(_first(row, "arrival_datetime")),
        aircraft_type=_text(_first(row, "aircraft_type")),
        fare_class_open=_text(_first(row, "fare_class_open")), base_fare_usd=base_fare,
    )


def flight_is_valid(booking: Booking, flight: Flight) -> bool:
    if flight.origin_airport != booking.origin_airport or flight.destination_airport != booking.destination_airport:
        return False
    if str(flight.flight_status).strip().lower() in {"cancelled", "canceled", "cxl"}:
        return False
    if flight.departure_datetime < booking.earliest_acceptable_departure:
        return False
    if not (WINDOW_START <= flight.departure_datetime <= WINDOW_END):
        return False
    if flight.open_seats_total < 0 or flight.open_seats_adjacent_max < 0:
        return False
    return flight.open_seats_total > 0


def valid_flights(booking: Booking, flights: Iterable[Flight]) -> list[Flight]:
    return [flight for flight in flights if flight_is_valid(booking, flight)]


def suggest(booking: Booking, flights: Iterable[Flight]) -> dict[str, Any]:
    candidates = valid_flights(booking, flights)
    singles = [f for f in candidates if f.open_seats_adjacent_max >= booking.party_size]
    if singles:
        legs = [{"flight_no": singles[0].flight_no, "passengers": booking.party_size}]
        return {"result": "SINGLE FLIGHT", "legs": legs, "flights": legs,
                "reason": "A single flight has adjacent seats for the whole party.",
                "booking_id": booking.booking_id, "valid_flights": candidates,
                "source": "rules", "agent_confirmation_required": True}

    if booking.party_size >= 2:
        split_first = booking.party_size - 1
        split_second = 1
        first_candidates = [f for f in candidates if f.open_seats_adjacent_max >= split_first]
        second_candidates = [f for f in candidates if f.open_seats_total >= split_second]
        for first in first_candidates:
            for second in second_candidates:
                if first.flight_no != second.flight_no:
                    legs = [{"flight_no": first.flight_no, "passengers": split_first},
                            {"flight_no": second.flight_no, "passengers": split_second}]
                    return {"result": "SPLIT PARTY", "legs": legs, "flights": legs,
                            "reason": "The party is split across two valid flights.",
                            "booking_id": booking.booking_id, "valid_flights": candidates,
                            "source": "rules", "agent_confirmation_required": True}

    return {"result": "NO SUGGESTION", "legs": [], "flights": [],
            "reason": "No valid single-flight or split-party option is available.",
            "booking_id": booking.booking_id, "valid_flights": candidates,
            "source": "rules", "agent_confirmation_required": True}


def validate_model_pick(
    booking: Booking,
    candidates: Sequence[Flight],
    oracle: Mapping[str, Any],
    pick: Mapping[str, Any],
) -> Optional[str]:
    """Validate a model choice. Returns a short rejection reason or None."""
    if not isinstance(pick, Mapping):
        return "model reply was not a JSON object"

    result = pick.get("result")
    oracle_result = oracle.get("result")
    if result not in {"SINGLE FLIGHT", "SPLIT PARTY"}:
        return "model result type is invalid"
    if result != oracle_result:
        return "model outcome does not match the rules oracle"

    legs = pick.get("legs")
    if not isinstance(legs, list) or not legs:
        return "model legs are missing or invalid"

    candidate_by_no = {flight.flight_no: flight for flight in candidates}
    if any(not isinstance(leg, Mapping) for leg in legs):
        return "model leg is invalid"

    for leg in legs:
        flight_no = leg.get("flight_no")
        if flight_no not in candidate_by_no:
            return "model named a flight that is not in the candidate list"
        passengers = parse_int(leg.get("passengers"))
        if passengers is None:
            return "model passenger count is invalid"
        flight = candidate_by_no[flight_no]
        if not flight_is_valid(booking, flight):
            return "model chose a flight that fails the existing rules"
        if passengers > flight.open_seats_total:
            return "model overfilled a flight"

    if result == "SINGLE FLIGHT":
        if len(legs) != 1:
            return "single-flight picks must contain exactly one leg"
        leg = legs[0]
        passengers = parse_int(leg.get("passengers"))
        flight = candidate_by_no[leg.get("flight_no")]
        if passengers != booking.party_size:
            return "single-flight passenger count does not equal party size"
        if flight.open_seats_adjacent_max < booking.party_size:
            return "single-flight adjacent seats are insufficient"
        return None

    if len(legs) != 2:
        return "split picks must contain exactly two legs"
    first, second = legs
    first_no, second_no = first.get("flight_no"), second.get("flight_no")
    if first_no == second_no:
        return "the same flight was used twice"
    first_passengers = parse_int(first.get("passengers"))
    second_passengers = parse_int(second.get("passengers"))
    if first_passengers != booking.party_size - 1 or second_passengers != 1:
        return "split passenger counts do not add to party size - 1 and 1"
    if first_passengers + second_passengers != booking.party_size:
        return "split passenger counts do not add to the party size"

    first_flight = candidate_by_no[first_no]
    second_flight = candidate_by_no[second_no]
    if first_flight.open_seats_adjacent_max < booking.party_size - 1:
        return "first split flight lacks adjacent seats"
    if second_flight.open_seats_total < 1:
        return "second split flight lacks an available seat"
    return None


def suggest_with_model(
    booking: Booking,
    flights: Iterable[Flight],
    model_client: Any = None,
) -> dict[str, Any]:
    oracle = suggest(booking, flights)
    candidates = list(oracle.get("valid_flights", []))
    if oracle["result"] == "NO SUGGESTION" or model_client is None:
        if oracle["result"] != "NO SUGGESTION" and model_client is None:
            oracle["fallback_note"] = "OpenRouter is not configured"
            oracle["source"] = "rules_fallback"
        return oracle

    try:
        pick = model_client.pick(booking, candidates, oracle["result"])
        reason = validate_model_pick(booking, candidates, oracle, pick)
        if reason:
            raise ValueError(reason)
        legs = pick["legs"]
        oracle.update({
            "result": pick["result"],
            "legs": legs,
            "flights": legs,
            "reason": str(pick.get("reason") or "Model-selected valid option."),
            "source": "model",
            "agent_confirmation_required": True,
        })
        oracle.pop("fallback_note", None)
        return oracle
    except Exception as exc:
        oracle.update({
            "source": "rules_fallback",
            "fallback_note": f"Model unavailable or invalid: {type(exc).__name__}",
        })
        return oracle


def _json_safe(result: Mapping[str, Any]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for key, value in result.items():
        if key == "valid_flights":
            continue
        output[key] = value
    return output


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Suggest safe storm rebooking options")
    parser.add_argument("--booking-id")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    try:
        from supabase_loader import create_supabase_client, get_table_names, load_supabase
        booking_table, flight_table = get_table_names()
        bookings, flights = load_supabase(create_supabase_client(), booking_table, flight_table)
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
        from openrouter_client import create_openrouter_client
        model_client = create_openrouter_client()
    except Exception:
        model_client = None

    result = suggest_with_model(booking, flights, model_client)
    if args.json:
        print(json.dumps(_json_safe(result), sort_keys=True))
    else:
        print(json.dumps(_json_safe(result), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
