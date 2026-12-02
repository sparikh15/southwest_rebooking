"""Rebooking rules: which flights are valid for a cancelled booking, which options exist, and the one
suggestion shown to the agent. It only suggests; nothing here books, holds or documents a seat.

Each rule is described in docs/RULES.md; rule ids (R1 to R10) are referenced below.
CLI: python -m suggest_rebooking --booking-id <id> [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

USABLE_STATUSES = frozenset({"scheduled", "delayed"})          # R1: never cancelled
WAIVER_WINDOW = (date(2026, 11, 18), date(2026, 11, 23))        # R2: inclusive, waiver-eligible only
SPLIT_WARNING = ("Split party: the customer must agree. Confirm that no child travels without an adult "
                 "before offering this; the service does not know who is a child.")

SINGLE, SPLIT, NONE = "SINGLE FLIGHT", "SPLIT PARTY", "NO SUGGESTION"
# R10: the status shown on the page for each kind of result
STATUS_BY_RESULT = {SINGLE: "ready_to_confirm", SPLIT: "split_party_confirm", NONE: "no_option_found"}

Option = dict[str, Any]
Result = dict[str, Any]
ModelClient = Callable[["Booking", list], Any]


@dataclass(frozen=True)
class Booking:
    booking_id: str
    party_size: int
    origin_airport: str
    destination_airport: str
    earliest_acceptable_departure: datetime
    lead_passenger_name: str = ""          # shown to the agent; never sent to the model
    cancellation_time: Optional[datetime] = None
    waiver_eligible: bool = False
    fare_class: str = ""
    cancelled_flight_no: str = ""          # for the split cross-reference note
    earliest_text: str = ""                # values exactly as stored in Supabase, for display
    cancellation_text: str = ""


@dataclass(frozen=True)
class Flight:
    flight_no: str
    origin_airport: str
    destination_airport: str
    departure_datetime: datetime
    open_seats_total: int
    open_seats_adjacent_max: int           # largest block of seats side by side
    flight_status: str
    weather_risk_flag: bool
    departure_text: str = ""               # exactly as stored in Supabase, for display


# ---- valid flights (R1, R2) -------------------------------------------------------------------

def in_waiver_window(when: datetime) -> bool:
    return WAIVER_WINDOW[0] <= when.date() <= WAIVER_WINDOW[1]


def rejection_reason(booking: Booking, flight: Flight) -> Optional[str]:
    """The first rule a flight breaks for this booking, or None when the flight is valid."""
    if (flight.origin_airport, flight.destination_airport) != (booking.origin_airport, booking.destination_airport):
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


# ---- options (R3 to R5) -----------------------------------------------------------------------

def leg_for(flight: Flight, passengers: int) -> dict[str, Any]:
    """One leg as the model sees it: flight facts and the passengers assigned, nothing about people."""
    return {
        "flight_no": flight.flight_no,
        "passengers": passengers,
        "departure": flight.departure_datetime.isoformat(),
        "open_seats_total": flight.open_seats_total,
        "open_seats_adjacent_max": flight.open_seats_adjacent_max,
        "status": flight.flight_status,
        "weather_risk_flag": flight.weather_risk_flag,
    }


def valid_options(booking: Booking, flights: Iterable[Flight]) -> list[Option]:
    """Every option the rules allow, best first, with ids 1..n.

    R3: if any valid flight has the whole party's seats side by side, only single-flight options exist.
    R4: otherwise (party - 1) side by side on one flight plus 1 seat on a different flight.
    R5: options are ordered by when the whole party has left (latest leg first), then by each leg's
        departure, then by flight number, so the order is deterministic.
    """
    size = booking.party_size
    if size < 1:
        return []
    candidates = sorted((f for f in flights if flight_is_valid(booking, f)),
                        key=lambda f: (f.departure_datetime, f.flight_no))

    singles = [f for f in candidates if f.open_seats_adjacent_max >= size]
    if singles:
        return [{"id": i, "type": SINGLE, "legs": [leg_for(f, size)]} for i, f in enumerate(singles, 1)]
    if size < 2:
        return []

    group = size - 1
    # Every valid flight has at least one open seat, so any different flight can take the last passenger.
    pairs = [(a, b) for a in candidates if a.open_seats_adjacent_max >= group
             for b in candidates if b.flight_no != a.flight_no]
    pairs.sort(key=lambda p: (max(p[0].departure_datetime, p[1].departure_datetime),
                              p[0].departure_datetime, p[1].departure_datetime,
                              p[0].flight_no, p[1].flight_no))
    return [{"id": i, "type": SPLIT, "legs": [leg_for(a, group), leg_for(b, 1)]}
            for i, (a, b) in enumerate(pairs, 1)]


def why_no_option(booking: Booking, flights: Iterable[Flight]) -> dict[str, int]:
    """Counts shown to the agent when no option exists (flights on the booking's route only)."""
    flights = list(flights)
    reasons = Counter(rejection_reason(booking, f) for f in flights)
    reasons.pop("other_route", None)
    valid = [f for f in flights if flight_is_valid(booking, f)]
    return {
        "flights_on_route": sum(reasons.values()),
        "cancelled": reasons["cancelled"],
        "before_earliest": reasons["before_earliest"],
        "outside_waiver_window": reasons["outside_waiver_window"],
        "no_open_seats": reasons["no_open_seats"],
        "inconsistent_seat_data": reasons["inconsistent_seat_data"],
        "valid_but_too_few_seats_together": reasons[None],
        "largest_block_side_by_side": max((f.open_seats_adjacent_max for f in valid), default=0),
    }


# ---- effective availability (R6) --------------------------------------------------------------

def effective_flights(flights: Iterable[Flight], confirmations: Iterable[Mapping[str, Any]]) -> list[Flight]:
    """Supabase seat counts minus the passengers already confirmed on each flight.

    Supabase open-seat counts are assumed NOT to change when an agent confirms, so every leg in the
    confirmations table is subtracted here and the same seats are never offered twice:
        open_seats_total        = max(0, open_seats_total - passengers)
        open_seats_adjacent_max = max(0, open_seats_adjacent_max - passengers)   (conservative)
    A leg matches a flight on flight_no and departure time.
    """
    used: Counter = Counter()
    for row in confirmations:
        legs = row.get("legs") or []
        if isinstance(legs, str):
            legs = json.loads(legs)
        for leg in legs:
            used[(leg.get("flight_no"), _parse_iso(leg.get("departure")))] += int(leg.get("passengers") or 0)

    def adjust(f: Flight) -> Flight:
        taken = used.get((f.flight_no, f.departure_datetime), 0)
        if not taken:
            return f
        return replace(f, open_seats_total=max(0, f.open_seats_total - taken),
                       open_seats_adjacent_max=max(0, f.open_seats_adjacent_max - taken))

    return [adjust(f) for f in flights]


def _parse_iso(text: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")) if text else None
    except ValueError:
        return None


# ---- the one suggestion (R7 to R9) ------------------------------------------------------------

def suggest(booking: Booking, flights: Iterable[Flight], model_client: Optional[ModelClient] = None) -> Result:
    """The one suggestion for a booking.

    R7: with no valid option the result is NO SUGGESTION and the model is never called.
    R8: otherwise the model chooses one option id; the id must be a real int naming a listed option.
    R9: any problem (not configured, timeout, HTTP error, bad JSON, unknown id) returns the first
        rules option with source "rules_fallback" and a fallback_note saying why.
    """
    flights = list(flights)
    options = valid_options(booking, flights)
    if not options:
        return {**_result(booking, NONE, [], "No valid single-flight or split-party option is available.", "rules"),
                "rejections": why_no_option(booking, flights)}

    first = options[0]
    rules_reason = ("A single flight has adjacent seats for the whole party." if first["type"] == SINGLE else
                    "No single flight has enough adjacent seats; the party is split across two different flights.")
    if model_client is None:
        return _fallback(booking, first, rules_reason, "OpenRouter is not configured")
    try:
        pick = model_client(booking, options)
        option_id = pick.get("option_id") if isinstance(pick, Mapping) else None
        # type() rather than isinstance(): JSON true and 1.0 would otherwise compare equal to 1
        chosen = next((o for o in options if type(option_id) is int and o["id"] == option_id), None)
        if chosen is None:
            raise ValueError("the reply did not name a listed option_id")
        reason = str(pick.get("reason") or "Model-selected valid option.")[:300]
        return _result(booking, chosen["type"], chosen["legs"], reason, "model")
    except Exception as exc:  # deliberate: any model problem falls back to the rules
        return _fallback(booking, first, rules_reason, f"Model unavailable or invalid: {_short(exc)}")


def _result(booking: Booking, kind: str, legs: list, reason: str, source: str) -> Result:
    return {
        "booking_id": booking.booking_id,
        "result": kind,
        "suggestion_status": STATUS_BY_RESULT[kind],
        "legs": legs,
        "reason": reason,
        "warnings": [SPLIT_WARNING] if kind == SPLIT else [],
        "agent_confirmation_required": True,
        "source": source,
    }


def _fallback(booking: Booking, option: Option, reason: str, note: str) -> Result:
    return {**_result(booking, option["type"], option["legs"], reason, "rules_fallback"), "fallback_note": note}


def _short(exc: Exception) -> str:
    """The error's own message (ours never contain keys or URLs), else its type."""
    text = str(exc).replace("OpenRouter call failed: ", "").strip()
    return text[:150] if text else type(exc).__name__


# ---- CLI --------------------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Suggest a rebooking for one cancelled booking")
    parser.add_argument("--booking-id", required=True)
    parser.add_argument("--json", action="store_true", help="compact JSON output")
    args = parser.parse_args(argv)

    from config import load_settings
    from openrouter_client import model_client
    from supabase_loader import SupabaseSource

    settings = load_settings()
    try:
        source = SupabaseSource.from_settings(settings)
        bookings, flights = source.load()
        flights = effective_flights(flights, source.load_confirmations())
    except Exception as exc:  # loader and config messages never contain keys or URLs
        return _fail(f"Unable to load booking data: {exc}", args.json)

    booking = next((b for b in bookings if b.booking_id == args.booking_id), None)
    if booking is None:
        return _fail(f"Booking {args.booking_id} not found", args.json)

    result = suggest(booking, flights, model_client(settings))
    print(json.dumps(result, sort_keys=True, indent=None if args.json else 2))
    return 0


def _fail(message: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"error": message}))
    else:
        print(message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
