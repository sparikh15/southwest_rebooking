"""What the agent page needs, without any HTTP: the waiting list, background suggestions, open times
and confirmations. See docs/ARCHITECTURE.md for the lifecycle of a suggestion and
docs/DECISIONS.md (D4, D7) for why it works this way.

State is in memory for the life of the process: the suggestion shown for each booking and the time
each booking was first opened. Restarting the server clears both.
"""
from __future__ import annotations

import threading
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from documentation import documentation_line, split_notes
from suggest_rebooking import Booking, Flight, ModelClient, Result, effective_flights, suggest, valid_options
from supabase_loader import DuplicateRow

TIMEOUT_NOTE = "Model unavailable, rules suggestion"
WORKERS = 2  # free models are slow and rate limited
_OLDEST = datetime.min.replace(tzinfo=timezone.utc)  # sorts a booking without a cancellation time last


class ServiceError(Exception):
    """An expected failure with the HTTP status, a stable code and a message safe to show the agent."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _leg_key(leg: dict) -> tuple:
    return leg["flight_no"], leg["departure"], leg["passengers"]


class RebookingService:
    def __init__(self, source_factory: Callable[[], Any], model_client: Optional[ModelClient] = None,
                 model_timeout: float = 15.0, workers: int = WORKERS, now: Callable[[], datetime] = _utc_now):
        self._source_factory = source_factory
        self._source = None
        self.model_client, self.timeout, self.now = model_client, model_timeout, now
        self._executor = ThreadPoolExecutor(max_workers=workers)
        self._lock = threading.Lock()          # guards the three dicts below
        self._confirm_lock = threading.Lock()  # one confirm at a time, so seats are never used twice
        self._suggestions: dict[str, Result] = {}
        self._pending: dict[str, Future] = {}
        self._opened: dict[str, datetime] = {}

    # ---- endpoints ----------------------------------------------------------------------------

    def list_bookings(self) -> list[dict]:
        """Waiting bookings, newest cancellation first, each with exactly one suggestion."""
        waiting, flights, _ = self._snapshot()
        self._queue(waiting, flights)
        self._settle(waiting, flights)
        return [self._row(b, flights) for b in waiting]

    def get_booking(self, booking_id: str) -> dict:
        """One booking. Starts its timing clock on the first open (R12); computes its suggestion if needed."""
        waiting, flights, confirmed = self._snapshot()
        booking = self._find(booking_id, waiting, confirmed)
        with self._lock:
            self._opened.setdefault(booking_id, self.now())
            queued = self._pending.get(booking_id)
            compute_now = booking_id not in self._suggestions and (queued is None or queued.cancel())
            if compute_now:
                self._pending.pop(booking_id, None)
        if compute_now:  # opened before its turn in the queue
            self._compute(booking, flights)
        else:
            self._settle([booking], flights)
        return self._row(booking, flights)

    def confirm(self, booking_id: str) -> dict:
        """Record the agent's decision for the suggestion currently shown (R11). Never books a flight."""
        with self._confirm_lock:
            waiting, flights, confirmed = self._snapshot()
            booking = self._find(booking_id, waiting, confirmed)
            with self._lock:
                shown = self._suggestions.get(booking_id)
                opened = self._opened.get(booking_id)
            if shown is None:
                raise ServiceError(409, "stale", "This suggestion is no longer current. "
                                                 "The row has been refreshed; review it and confirm again.")
            if shown["suggestion_status"] == "no_option_found":
                raise ServiceError(422, "no_option",
                                   "No flight met the rules for this booking, so there is nothing to confirm.")
            # Re-check against current effective availability: the shown legs must still be a valid option.
            still_valid = {tuple(map(_leg_key, o["legs"])) for o in valid_options(booking, flights)}
            if tuple(map(_leg_key, shown["legs"])) not in still_valid:
                with self._lock:
                    self._suggestions.pop(booking_id, None)
                flight_nos = " and ".join(leg["flight_no"] for leg in shown["legs"])
                raise ServiceError(409, "seats_gone", f"The seats on {flight_nos} are no longer available. "
                                                      "The row has been refreshed with a new suggestion.")
            shown_row = booking_row(booking, shown, flights)["suggestion"]  # the exact text the agent reviewed
            row = self._confirmation_row(booking_id, shown, shown_row, opened, self.now())
            try:
                self._src().insert_confirmation(row)
            except DuplicateRow:
                raise ServiceError(409, "already_confirmed", f"{booking_id} has already been confirmed.") from None
            except Exception as exc:  # loader messages never contain keys or URLs
                raise ServiceError(502, "save_failed", f"Could not record the confirmation. {exc}") from None
            with self._lock:
                self._suggestions.pop(booking_id, None)
                self._opened.pop(booking_id, None)
            return {"confirmed": True, "booking_id": booking_id,
                    "confirmed_at": row["confirmed_at"], "elapsed_seconds": row["elapsed_seconds"]}

    # ---- data ---------------------------------------------------------------------------------

    def _src(self):
        if self._source is None:
            try:
                self._source = self._source_factory()
            except Exception as exc:
                raise ServiceError(503, "not_configured", f"Supabase is not configured: {exc}") from None
        return self._source

    def _snapshot(self) -> tuple[list[Booking], list[Flight], set[str]]:
        """Fresh data: waiting bookings (newest cancellation first), effective flights, confirmed ids."""
        source = self._src()
        try:
            bookings, flights = source.load()
            confirmations = source.load_confirmations()
        except Exception as exc:  # loader messages never contain keys or URLs
            raise ServiceError(502, "load_failed", f"Could not read bookings from Supabase. {exc}") from None
        confirmed = {str(row.get("booking_id")) for row in confirmations}
        waiting = sorted((b for b in bookings if b.booking_id not in confirmed),
                         key=lambda b: (b.cancellation_time or _OLDEST, b.booking_id), reverse=True)
        return waiting, effective_flights(flights, confirmations), confirmed

    @staticmethod
    def _find(booking_id: str, waiting: list[Booking], confirmed: set[str]) -> Booking:
        booking = next((b for b in waiting if b.booking_id == booking_id), None)
        if booking is not None:
            return booking
        if booking_id in confirmed:
            raise ServiceError(409, "already_confirmed", f"{booking_id} has already been confirmed.")
        raise ServiceError(404, "not_found", f"Booking {booking_id} was not found.")

    # ---- suggestions --------------------------------------------------------------------------

    def _compute(self, booking: Booking, flights: list[Flight]) -> Result:
        result = suggest(booking, flights, self.model_client)
        with self._lock:
            self._pending.pop(booking.booking_id, None)
            # setdefault: a result that arrives after a timeout fallback was shown never replaces it
            return self._suggestions.setdefault(booking.booking_id, result)

    def _queue(self, bookings: list[Booking], flights: list[Flight]) -> None:
        """Queue every booking without a suggestion, in list order (newest first)."""
        with self._lock:
            for b in bookings:
                if b.booking_id not in self._suggestions and b.booking_id not in self._pending:
                    self._pending[b.booking_id] = self._executor.submit(self._compute, b, flights)

    def _settle(self, bookings: list[Booking], flights: list[Flight]) -> None:
        """Wait at most the model timeout; anything still pending gets the rules option, labelled."""
        with self._lock:
            futures = [self._pending[b.booking_id] for b in bookings if b.booking_id in self._pending]
        if futures:
            wait(futures, timeout=self.timeout)
        for b in bookings:
            with self._lock:
                if b.booking_id in self._suggestions:
                    continue
                queued = self._pending.pop(b.booking_id, None)
                if queued is not None:
                    queued.cancel()  # a queued call is skipped; a running one cannot replace what is shown
                result = suggest(b, flights, None)
                if result["source"] == "rules_fallback":
                    result["fallback_note"] = TIMEOUT_NOTE
                self._suggestions[b.booking_id] = result

    # ---- shapes -------------------------------------------------------------------------------

    def _row(self, booking: Booking, flights: list[Flight]) -> dict:
        with self._lock:
            result = self._suggestions[booking.booking_id]
        return booking_row(booking, result, flights)

    @staticmethod
    def _confirmation_row(booking_id: str, shown: Result, shown_row: dict, opened: Optional[datetime],
                          now: datetime) -> dict:
        return {
            "booking_id": booking_id,
            "suggestion_status": shown["suggestion_status"],
            "source": shown["source"],
            "legs": [{"flight_no": leg["flight_no"], "departure": leg["departure"], "passengers": leg["passengers"]}
                     for leg in shown["legs"]],
            "documentation_line": shown_row["documentation_line"],
            "notes": shown_row["notes"],
            "opened_at": opened.isoformat() if opened else None,
            "confirmed_at": now.isoformat(),
            "elapsed_seconds": round((now - opened).total_seconds()) if opened else None,
        }


def booking_row(booking: Booking, result: Result, flights: list[Flight]) -> dict:
    """The JSON row the page renders. Times are the values exactly as stored in Supabase."""
    stored_text = {(f.flight_no, f.departure_datetime.isoformat()): f.departure_text for f in flights}
    legs = [{
        "flight_no": leg["flight_no"],
        "departure_datetime": stored_text.get((leg["flight_no"], leg["departure"])) or leg["departure"],
        "passengers": leg["passengers"],
        "open_seats_total": leg["open_seats_total"],
        "open_seats_adjacent_max": leg["open_seats_adjacent_max"],
        "status": leg["status"],
        "weather_risk_flag": leg["weather_risk_flag"],
    } for leg in result["legs"]]
    is_split = result["suggestion_status"] == "split_party_confirm"
    return {
        "booking_id": booking.booking_id,
        "lead_passenger_name": booking.lead_passenger_name,
        "party_size": booking.party_size,
        "origin_airport": booking.origin_airport,
        "destination_airport": booking.destination_airport,
        "earliest_acceptable_departure": booking.earliest_text or booking.earliest_acceptable_departure.isoformat(),
        "cancellation_time": booking.cancellation_text,
        "waiver_eligible": booking.waiver_eligible,
        "fare_class": booking.fare_class,
        "suggestion": {
            "suggestion_status": result["suggestion_status"],
            "source": result["source"],
            "reason": result["reason"],
            "fallback_note": result.get("fallback_note"),
            "warnings": result["warnings"],
            "rejections": result.get("rejections"),
            "legs": legs,
            # R13: recorded with the confirmation; nothing to record when there is no flight
            "documentation_line": documentation_line(booking) if legs else None,
            "notes": split_notes(booking, legs) if is_split else [],
        },
    }
