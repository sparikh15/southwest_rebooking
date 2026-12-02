"""Agent rebooking page backend: standard-library HTTP server on localhost.

Endpoints
  GET  /api/bookings                 waiting list, newest cancellation first, one suggestion per row
  GET  /api/bookings/<id>            one row; records when the agent first opened it
  POST /api/bookings/<id>/confirm    records the agent's decision (it never books a flight)
Anything else is served from web/dist (the built React page).

Suggestions are cached in memory for the life of the process; restarting clears them, and also clears
the opened_at times that are only written to Supabase on Confirm.
"""
from __future__ import annotations

import json
import mimetypes
import re
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import unquote, urlparse

from suggest_rebooking import Booking, Flight, effective_flights, suggest, valid_options

DIST = Path(__file__).resolve().parent / "web" / "dist"
FALLBACK_NOTE = "Model unavailable, rules suggestion"


class ServiceError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _leg_key(leg: dict) -> tuple:
    return leg["flight_no"], leg["departure"], leg["passengers"]


class RebookingService:
    """Waiting list, background suggestions, open times and confirmations. No HTTP in here."""

    def __init__(self, source_factory: Callable[[], Any], model_client: Any = None, model_timeout: float = 15.0,
                 workers: int = 2, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self._source_factory = source_factory
        self._source = None
        self.model_client, self.timeout, self.now = model_client, model_timeout, now
        self._executor = ThreadPoolExecutor(max_workers=workers)
        self._lock = threading.Lock()          # guards the three dicts below
        self._confirm_lock = threading.Lock()  # one confirm at a time, so seats are never used twice
        self._suggestions: dict[str, dict] = {}
        self._pending: dict[str, Any] = {}
        self._opened: dict[str, datetime] = {}

    # ---- data -------------------------------------------------------------------------------
    def _src(self):
        if self._source is None:
            try:
                self._source = self._source_factory()
            except Exception as exc:
                raise ServiceError(503, "not_configured", f"Supabase is not configured: {exc}")
        return self._source

    def _snapshot(self) -> tuple[list[Booking], list[Flight], set[str]]:
        source = self._src()
        try:
            bookings, flights = source.load()
            confirmations = source.load_confirmations()
        except ServiceError:
            raise
        except Exception as exc:  # loader messages never contain keys or URLs
            raise ServiceError(502, "load_failed", f"Could not read bookings from Supabase. {exc}")
        confirmed = {str(row.get("booking_id")) for row in confirmations}
        waiting = sorted((b for b in bookings if b.booking_id not in confirmed),
                         key=lambda b: (b.cancellation_time is not None, b.cancellation_time or datetime.min.replace(
                             tzinfo=timezone.utc), b.booking_id), reverse=True)
        return waiting, effective_flights(flights, confirmations), confirmed

    # ---- suggestions ------------------------------------------------------------------------
    def _compute(self, booking: Booking, flights: list[Flight]) -> dict:
        result = suggest(booking, flights, self.model_client)
        with self._lock:
            self._pending.pop(booking.booking_id, None)
            return self._suggestions.setdefault(booking.booking_id, result)

    def _start(self, bookings: list[Booking], flights: list[Flight]) -> None:
        """Queue every booking without a suggestion, newest first (the list is already in that order)."""
        with self._lock:
            for b in bookings:
                if b.booking_id not in self._suggestions and b.booking_id not in self._pending:
                    self._pending[b.booking_id] = self._executor.submit(self._compute, b, flights)

    def _collect(self, bookings: list[Booking], flights: list[Flight]) -> None:
        """Wait at most the model timeout; anything still pending gets the rules option, labelled."""
        with self._lock:
            futures = [self._pending[b.booking_id] for b in bookings if b.booking_id in self._pending]
        if futures:
            wait(futures, timeout=self.timeout)
        for b in bookings:
            with self._lock:
                if b.booking_id in self._suggestions:
                    continue
                future = self._pending.pop(b.booking_id, None)
                if future is not None:
                    future.cancel()  # a queued call is skipped; a running one cannot replace what is shown
                result = suggest(b, flights, None)
                if result["source"] == "rules_fallback":
                    result["fallback_note"] = FALLBACK_NOTE
                self._suggestions[b.booking_id] = result

    # ---- endpoints --------------------------------------------------------------------------
    def list_bookings(self) -> list[dict]:
        waiting, flights, _ = self._snapshot()
        self._start(waiting, flights)
        self._collect(waiting, flights)
        return [self._row(b, flights) for b in waiting]

    def get_booking(self, booking_id: str) -> dict:
        waiting, flights, confirmed = self._snapshot()
        booking = self._find(booking_id, waiting, confirmed)
        with self._lock:
            self._opened.setdefault(booking_id, self.now())  # the clock starts on the first open only
            future = self._pending.get(booking_id)
            run_now = booking_id not in self._suggestions and (future is None or future.cancel())
            if run_now:
                self._pending.pop(booking_id, None)
        if run_now:  # opened before its turn in the queue: compute it now
            self._compute(booking, flights)
        else:
            self._collect([booking], flights)
        return self._row(booking, flights)

    def confirm(self, booking_id: str) -> dict:
        with self._confirm_lock:
            waiting, flights, confirmed = self._snapshot()
            booking = self._find(booking_id, waiting, confirmed)
            with self._lock:
                shown = self._suggestions.get(booking_id)
            if shown is None:
                raise ServiceError(409, "stale", "This suggestion is no longer current. "
                                                 "The row has been refreshed; review it and confirm again.")
            if shown["suggestion_status"] == "no_option_found":
                raise ServiceError(422, "no_option", "No flight met the rules for this booking, so there is "
                                                     "nothing to confirm.")
            # Re-check against current effective availability: the shown legs must still be a valid option.
            current = {tuple(map(_leg_key, o["legs"])) for o in valid_options(booking, flights)}
            if tuple(map(_leg_key, shown["legs"])) not in current:
                with self._lock:
                    self._suggestions.pop(booking_id, None)
                names = " and ".join(leg["flight_no"] for leg in shown["legs"])
                raise ServiceError(409, "seats_gone", f"The seats on {names} are no longer available. "
                                                      "The row has been refreshed with a new suggestion.")
            now = self.now()
            with self._lock:
                opened = self._opened.get(booking_id)
            row = {
                "booking_id": booking_id,
                "suggestion_status": shown["suggestion_status"],
                "source": shown["source"],
                "legs": [{"flight_no": leg["flight_no"], "departure": leg["departure"],
                          "passengers": leg["passengers"]} for leg in shown["legs"]],
                "opened_at": opened.isoformat() if opened else None,
                "confirmed_at": now.isoformat(),
                "elapsed_seconds": round((now - opened).total_seconds()) if opened else None,
            }
            from supabase_loader import DuplicateRow
            try:
                self._src().insert_confirmation(row)
            except DuplicateRow:
                raise ServiceError(409, "already_confirmed", f"{booking_id} has already been confirmed.")
            except Exception as exc:
                raise ServiceError(502, "save_failed", f"Could not record the confirmation. {exc}")
            with self._lock:
                self._suggestions.pop(booking_id, None)
                self._opened.pop(booking_id, None)
            return {"confirmed": True, "booking_id": booking_id,
                    "confirmed_at": row["confirmed_at"], "elapsed_seconds": row["elapsed_seconds"]}

    # ---- helpers ----------------------------------------------------------------------------
    @staticmethod
    def _find(booking_id: str, waiting: list[Booking], confirmed: set[str]) -> Booking:
        booking = next((b for b in waiting if b.booking_id == booking_id), None)
        if booking is not None:
            return booking
        if booking_id in confirmed:
            raise ServiceError(409, "already_confirmed", f"{booking_id} has already been confirmed.")
        raise ServiceError(404, "not_found", f"Booking {booking_id} was not found.")

    def _row(self, booking: Booking, flights: list[Flight]) -> dict:
        with self._lock:
            result = self._suggestions[booking.booking_id]
            opened = self._opened.get(booking.booking_id)
        text = {(f.flight_no, f.departure_datetime.isoformat()): f.departure_text for f in flights}
        legs = [{
            "flight_no": leg["flight_no"],
            "departure_datetime": text.get((leg["flight_no"], leg["departure"])) or leg["departure"],
            "passengers": leg["passengers"],
            "open_seats_total": leg["open_seats_total"],
            "open_seats_adjacent_max": leg["open_seats_adjacent_max"],
            "status": leg["status"],
            "weather_risk_flag": leg["weather_risk_flag"],
        } for leg in result["legs"]]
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
            "opened": opened is not None,
            "suggestion": {
                "suggestion_status": result["suggestion_status"],
                "source": result["source"],
                "reason": result["reason"],
                "fallback_note": result.get("fallback_note"),
                "warnings": result["warnings"],
                "rejections": result.get("rejections"),
                "legs": legs,
            },
        }


ROUTE = re.compile(r"^/api/bookings(?:/([^/]+)(/confirm)?)?/?$")


def make_handler(service: RebookingService, dist: Path = DIST):
    class Handler(BaseHTTPRequestHandler):
        server_version = "rebooking"

        def log_message(self, fmt, *args):  # one short line per request, no headers
            print(f"{self.command} {self.path.split('?')[0]} -> {args[1] if len(args) > 1 else ''}")

        def _json(self, status: int, body: Any) -> None:
            data = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _api(self, method: str) -> None:
            match = ROUTE.match(urlparse(self.path).path)
            if not match:
                return self._json(404, {"error": "Unknown API path.", "code": "not_found"})
            booking_id = unquote(match.group(1)) if match.group(1) else None
            confirm = bool(match.group(2))
            try:
                if method == "GET" and booking_id is None:
                    return self._json(200, {"bookings": service.list_bookings()})
                if method == "GET" and booking_id and not confirm:
                    return self._json(200, {"booking": service.get_booking(booking_id)})
                if method == "POST" and booking_id and confirm:
                    return self._json(200, service.confirm(booking_id))
                return self._json(405, {"error": "Method not allowed.", "code": "method"})
            except ServiceError as exc:
                return self._json(exc.status, {"error": exc.message, "code": exc.code})
            except Exception as exc:  # never echo internals that might hold a URL
                print(f"Unexpected error: {type(exc).__name__}")
                return self._json(500, {"error": "Unexpected server error.", "code": "internal"})

        def do_GET(self):
            path = urlparse(self.path).path
            if path.startswith("/api/"):
                return self._api("GET")
            self._static(path)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            if urlparse(self.path).path.startswith("/api/"):
                return self._api("POST")
            self._json(405, {"error": "Method not allowed.", "code": "method"})

        def _static(self, path: str) -> None:
            root = dist.resolve()
            target = (root / unquote(path).lstrip("/")).resolve()
            if root not in target.parents and target != root or not target.is_file():
                target = root / "index.html"  # single page: unknown paths get the page
            if not target.is_file():
                data = b"web/dist not found. Run `npm run build` in web/, or use the Vite dev server on :5173."
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def create_service() -> RebookingService:
    from openrouter_client import model_client_from_env, model_timeout
    from supabase_loader import SupabaseSource
    return RebookingService(SupabaseSource.from_env, model_client_from_env(), model_timeout())


def main(port: Optional[int] = None) -> None:
    from supabase_loader import env_value, load_env_file
    port = port or int(env_value("PORT", load_env_file()) or 8000)
    service = create_service()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(service))
    print(f"Rebooking API on http://localhost:{port} (model: "
          f"{'configured' if service.model_client else 'not configured, rules only'})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
