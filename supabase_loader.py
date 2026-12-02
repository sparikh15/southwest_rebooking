"""Supabase access over its REST API (standard library only).

Reads the cancelled-booking and open-seat tables, reads and inserts confirmation rows. Rows missing a
required value are skipped. Errors name the table and the reason, never a key or URL.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from config import Settings
from http_errors import describe
from suggest_rebooking import Booking, Flight

UTC = timezone.utc
PAGE_SIZE = 1000
TIMEOUT_SECONDS = 20.0


class DuplicateRow(Exception):
    """An insert hit the table's primary key (for example a booking confirmed twice)."""


# ---- parsing ----------------------------------------------------------------------------------

def parse_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool) or value is None:
        return value
    text = str(value).strip().lower()
    return True if text in {"true", "t", "yes", "1"} else False if text in {"false", "f", "no", "0"} else None


def parse_int(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip()) if value is not None and str(value).strip() else None
    except ValueError:
        return None


def parse_datetime(value: Any) -> Optional[datetime]:
    """A timezone-aware UTC datetime; a value without a zone is taken as UTC."""
    if isinstance(value, datetime):
        result = value
    else:
        text = _text(value)
        if not text:
            return None
        try:
            result = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        except ValueError:
            return None
    return (result if result.tzinfo else result.replace(tzinfo=UTC)).astimezone(UTC)


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def parse_booking(row: Mapping[str, Any]) -> Optional[Booking]:
    """Required: booking_id, party_size, origin, destination, earliest departure, cancellation_time,
    waiver_eligible. Optional (display and notes only): lead_passenger_name, fare_class, cancelled_flight_no."""
    party_size = parse_int(row.get("party_size"))
    earliest = parse_datetime(row.get("earliest_acceptable_departure"))
    cancelled_at = parse_datetime(row.get("cancellation_time"))
    waiver = parse_bool(row.get("waiver_eligible"))
    required = (row.get("booking_id"), party_size is not None, row.get("origin_airport"),
                row.get("destination_airport"), earliest, cancelled_at, waiver is not None)
    if not all(required):
        return None
    return Booking(
        _text(row["booking_id"]), party_size,
        _text(row["origin_airport"]).upper(), _text(row["destination_airport"]).upper(), earliest,
        lead_passenger_name=_text(row.get("lead_passenger_name")),
        cancellation_time=cancelled_at, waiver_eligible=waiver, fare_class=_text(row.get("fare_class")),
        cancelled_flight_no=_text(row.get("cancelled_flight_no")),
        earliest_text=_text(row["earliest_acceptable_departure"]), cancellation_text=_text(row["cancellation_time"]),
    )


def parse_flight(row: Mapping[str, Any]) -> Optional[Flight]:
    departure = parse_datetime(row.get("departure_datetime"))
    total = parse_int(row.get("open_seats_total"))
    adjacent = parse_int(row.get("open_seats_adjacent_max"))
    weather = parse_bool(row.get("weather_risk_flag"))
    required = (row.get("flight_no"), row.get("origin_airport"), row.get("destination_airport"), departure,
                total is not None, adjacent is not None, row.get("flight_status"), weather is not None)
    if not all(required):
        return None
    return Flight(
        _text(row["flight_no"]), _text(row["origin_airport"]).upper(), _text(row["destination_airport"]).upper(),
        departure, total, adjacent, _text(row["flight_status"]).lower(), weather,
        departure_text=_text(row["departure_datetime"]),
    )


# ---- HTTP -------------------------------------------------------------------------------------

def _headers(key: str) -> dict[str, str]:
    return {"apikey": key, "Authorization": f"Bearer {key}", "Accept": "application/json"}


def _endpoint(url: str, table: str) -> str:
    return f"{url.rstrip('/')}/rest/v1/{quote(table, safe='')}"


def fetch_table(url: str, key: str, table: str, timeout: float = TIMEOUT_SECONDS,
                page_size: int = PAGE_SIZE) -> list[dict[str, Any]]:
    """Every row of a table, read in pages."""
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        request = Request(f"{_endpoint(url, table)}?select=*&limit={page_size}&offset={offset}",
                          headers={**_headers(key), "Range": f"{offset}-{offset + page_size - 1}"})
        try:
            with urlopen(request, timeout=timeout) as response:
                page = json.loads(response.read().decode("utf-8") or "[]")
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Supabase query failed for table '{table}': {describe(exc)}") from None
        if not isinstance(page, list):
            raise RuntimeError(f"Supabase returned an invalid response for table '{table}'")
        rows.extend(page)
        if len(page) < page_size:
            return rows
        offset += page_size


def insert_row(url: str, key: str, table: str, row: Mapping[str, Any], timeout: float = TIMEOUT_SECONDS) -> None:
    """Insert one row. Raises DuplicateRow on a primary-key conflict, RuntimeError on anything else."""
    request = Request(_endpoint(url, table), method="POST", data=json.dumps(row).encode("utf-8"),
                      headers={**_headers(key), "Content-Type": "application/json", "Prefer": "return=minimal"})
    try:
        with urlopen(request, timeout=timeout):
            return
    except HTTPError as exc:
        if exc.code == 409:
            raise DuplicateRow(f"A row with this key already exists in '{table}'") from None
        raise RuntimeError(f"Supabase insert failed for table '{table}': {describe(exc)}") from None
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Supabase insert failed for table '{table}': {describe(exc)}") from None


# ---- source used by the service, CLI and timing report ------------------------------------------

class SupabaseSource:
    """Everything the service reads from or writes to Supabase. The key stays in this object, on the server."""

    def __init__(self, url: str, key: str, bookings_table: str, flights_table: str, confirmations_table: str):
        self._url, self._key = url, key
        self.bookings_table, self.flights_table, self.confirmations_table = (
            bookings_table, flights_table, confirmations_table)

    @classmethod
    def from_settings(cls, settings: Settings) -> "SupabaseSource":
        settings.require_supabase()
        return cls(settings.supabase_url, settings.supabase_key, settings.bookings_table,
                   settings.flights_table, settings.confirmations_table)

    def load(self) -> tuple[list[Booking], list[Flight]]:
        bookings = [b for b in map(parse_booking, fetch_table(self._url, self._key, self.bookings_table)) if b]
        flights = [f for f in map(parse_flight, fetch_table(self._url, self._key, self.flights_table)) if f]
        return bookings, flights

    def load_confirmations(self) -> list[dict[str, Any]]:
        try:
            return fetch_table(self._url, self._key, self.confirmations_table)
        except RuntimeError as exc:
            if "HTTP 404" in str(exc):
                raise RuntimeError(
                    f"The confirmations table '{self.confirmations_table}' does not exist yet. Run "
                    "supabase/rebooking_confirmation.sql in the Supabase SQL Editor, then press Retry.") from None
            raise

    def insert_confirmation(self, row: Mapping[str, Any]) -> None:
        try:
            insert_row(self._url, self._key, self.confirmations_table, row)
        except RuntimeError as exc:
            if "HTTP 400" in str(exc) and "column" in str(exc):
                raise RuntimeError(
                    f"The confirmations table '{self.confirmations_table}' is missing a column. Run the "
                    "migration at the end of supabase/rebooking_confirmation.sql, then confirm again.") from None
            raise
