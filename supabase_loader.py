"""Supabase access (standard library only). Error messages name the table and the problem, never a key or URL."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from suggest_rebooking import Booking, Flight

UTC = timezone.utc
ENV_FILE = Path(__file__).resolve().parent / ".env"


class DuplicateRow(Exception):
    """The insert hit the table's primary key (for example a booking confirmed twice)."""


def parse_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {"true", "t", "yes", "1"}:
        return True
    if text in {"false", "f", "no", "0"}:
        return False
    return None


def parse_int(value: Any) -> Optional[int]:
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(str(value).strip())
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


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def env_value(name: str, file_values: Optional[Mapping[str, str]] = None) -> Optional[str]:
    value = os.getenv(name)
    if value:
        return value
    if file_values:
        return file_values.get(name)
    return None


def _describe(exc: BaseException) -> str:
    """A real reason for a failed request, without the URL (which may carry the project id)."""
    if isinstance(exc, HTTPError):
        detail = ""
        try:
            body = json.loads(exc.read().decode("utf-8") or "{}")
            detail = str(body.get("message") or body.get("hint") or "")[:200] if isinstance(body, dict) else ""
        except Exception:
            pass
        return f"HTTP {exc.code} {exc.reason}" + (f": {detail}" if detail else "")
    if isinstance(exc, URLError):
        return f"network error: {exc.reason}"
    if isinstance(exc, TimeoutError):
        return "timed out"
    if isinstance(exc, json.JSONDecodeError):
        return "response was not JSON"
    return type(exc).__name__


def _headers(key: str) -> dict[str, str]:
    return {"apikey": key, "Authorization": f"Bearer {key}", "Accept": "application/json"}


def fetch_table(url: str, key: str, table: str, timeout: float = 20.0, page_size: int = 1000) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        endpoint = f"{url.rstrip('/')}/rest/v1/{quote(table, safe='')}?select=*&limit={page_size}&offset={offset}"
        request = Request(endpoint, headers={**_headers(key), "Range": f"{offset}-{offset + page_size - 1}"})
        try:
            with urlopen(request, timeout=timeout) as response:
                page = json.loads(response.read().decode("utf-8") or "[]")
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Supabase query failed for table '{table}': {_describe(exc)}") from None
        if not isinstance(page, list):
            raise RuntimeError(f"Supabase returned an invalid response for table '{table}'")
        rows.extend(page)
        if len(page) < page_size:
            break
        offset += page_size
    return rows


def insert_row(url: str, key: str, table: str, row: Mapping[str, Any], timeout: float = 20.0) -> None:
    """Insert one row. Raises DuplicateRow on a primary-key conflict, RuntimeError on anything else."""
    request = Request(f"{url.rstrip('/')}/rest/v1/{quote(table, safe='')}", method="POST",
                      data=json.dumps(row).encode("utf-8"),
                      headers={**_headers(key), "Content-Type": "application/json", "Prefer": "return=minimal"})
    try:
        with urlopen(request, timeout=timeout):
            return
    except HTTPError as exc:
        if exc.code == 409:
            raise DuplicateRow(f"A row with this key already exists in '{table}'") from None
        raise RuntimeError(f"Supabase insert failed for table '{table}': {_describe(exc)}") from None
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Supabase insert failed for table '{table}': {_describe(exc)}") from None


def load_env_file(path: Path = ENV_FILE) -> dict[str, str]:
    values: dict[str, str] = {}
    candidate = Path(path)
    if not candidate.exists():
        return values
    for raw in candidate.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key, value = line.split("=", 1)
        elif ":" in line:
            key, value = line.split(":", 1)
        else:
            continue
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def create_supabase_config(file_values: Optional[Mapping[str, str]] = None) -> tuple[str, str]:
    values = file_values if file_values is not None else load_env_file()
    url = env_value("SUPABASE_URL", values)
    key = env_value("SUPABASE_KEY", values) or env_value("SUPABASE_ANON_KEY", values)  # older name still read
    if not url or not key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_KEY are required (set them in .env)")
    return url, key


def get_table_names(file_values: Optional[Mapping[str, str]] = None) -> tuple[str, str, str]:
    """(cancelled bookings, open seats, confirmations) table names."""
    values = file_values if file_values is not None else load_env_file()
    return (env_value("CANCELLED_BOOKINGS_TABLE", values) or "cancelled_booking",
            env_value("OPEN_SEATS_TABLE", values) or "open_booking",
            env_value("CONFIRMATIONS_TABLE", values) or "rebooking_confirmation")


def parse_booking(row: Mapping[str, Any]) -> Optional[Booking]:
    booking_id = row.get("booking_id")
    party_size = parse_int(row.get("party_size"))
    origin = row.get("origin_airport")
    destination = row.get("destination_airport")
    earliest = parse_datetime(row.get("earliest_acceptable_departure"))
    cancelled_at = parse_datetime(row.get("cancellation_time"))
    waiver = parse_bool(row.get("waiver_eligible"))
    if not all((booking_id, party_size is not None, origin, destination, earliest,
                cancelled_at, waiver is not None)):
        return None
    return Booking(_text(booking_id), party_size, _text(origin).upper(), _text(destination).upper(), earliest,
                   lead_passenger_name=_text(row.get("lead_passenger_name")),
                   cancellation_time=cancelled_at, waiver_eligible=waiver,
                   fare_class=_text(row.get("fare_class")),
                   earliest_text=_text(row.get("earliest_acceptable_departure")),
                   cancellation_text=_text(row.get("cancellation_time")))


def parse_flight(row: Mapping[str, Any]) -> Optional[Flight]:
    flight_no = row.get("flight_no")
    origin = row.get("origin_airport")
    destination = row.get("destination_airport")
    departure = parse_datetime(row.get("departure_datetime"))
    total = parse_int(row.get("open_seats_total"))
    adjacent = parse_int(row.get("open_seats_adjacent_max"))
    status = row.get("flight_status")
    weather = parse_bool(row.get("weather_risk_flag"))
    if not all((flight_no, origin, destination, departure, total is not None,
                adjacent is not None, status, weather is not None)):
        return None
    return Flight(_text(flight_no), _text(origin).upper(), _text(destination).upper(), departure, total, adjacent,
                  _text(status).lower(), weather, departure_text=_text(row.get("departure_datetime")))


def load_supabase(url: str, key: str, booking_table: str, flight_table: str) -> tuple[list[Booking], list[Flight]]:
    bookings = [b for b in map(parse_booking, fetch_table(url, key, booking_table)) if b]
    flights = [f for f in map(parse_flight, fetch_table(url, key, flight_table)) if f]
    return bookings, flights


class SupabaseSource:
    """Everything the service reads from or writes to Supabase. Keys stay here, on the server."""

    def __init__(self, url: str, key: str, booking_table: str, flight_table: str, confirmations_table: str):
        self._url, self._key = url, key
        self.booking_table, self.flight_table, self.confirmations_table = (
            booking_table, flight_table, confirmations_table)

    @classmethod
    def from_env(cls) -> "SupabaseSource":
        values = load_env_file()
        return cls(*create_supabase_config(values), *get_table_names(values))

    def load(self) -> tuple[list[Booking], list[Flight]]:
        return load_supabase(self._url, self._key, self.booking_table, self.flight_table)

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
        insert_row(self._url, self._key, self.confirmations_table, row)
