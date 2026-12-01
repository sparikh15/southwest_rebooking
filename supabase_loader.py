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


def env_value(name: str, file_values: Optional[Mapping[str, str]] = None) -> Optional[str]:
    value = os.getenv(name)
    if value:
        return value
    if file_values:
        return file_values.get(name)
    return None


def fetch_table(url: str, key: str, table: str, timeout: float = 20.0, page_size: int = 1000) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        endpoint = f"{url.rstrip('/')}/rest/v1/{quote(table, safe='')}?select=*&limit={page_size}&offset={offset}"
        request = Request(endpoint, headers={
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
            "Range": f"{offset}-{offset + page_size - 1}",
        })
        try:
            with urlopen(request, timeout=timeout) as response:
                page = json.loads(response.read().decode("utf-8") or "[]")
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Supabase query failed for table '{table}'") from exc
        if not isinstance(page, list):
            raise RuntimeError(f"Supabase returned an invalid response for table '{table}'")
        rows.extend(page)
        if len(page) < page_size:
            break
        offset += page_size
    return rows


def load_env_file(path: str = ".env") -> dict[str, str]:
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
    key = env_value("SUPABASE_KEY", values) or env_value("SUPABASE_ANON_KEY", values)
    if not url or not key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_KEY (or SUPABASE_ANON_KEY) are required")
    return url, key


def parse_booking(row: Mapping[str, Any]) -> Optional[Booking]:
    booking_id = row.get("booking_id")
    party_size = parse_int(row.get("party_size"))
    origin = row.get("origin_airport")
    destination = row.get("destination_airport")
    earliest = parse_datetime(row.get("earliest_acceptable_departure"))
    if not all((booking_id, party_size is not None, origin, destination, earliest)):
        return None
    return Booking(str(booking_id).strip(), party_size, str(origin).strip().upper(),
                   str(destination).strip().upper(), earliest)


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
    return Flight(str(flight_no).strip(), str(origin).strip().upper(),
                  str(destination).strip().upper(), departure, total, adjacent,
                  str(status).strip().lower(), weather)


def load_supabase(url: str, key: str, booking_table: str, flight_table: str) -> tuple[list[Booking], list[Flight]]:
    bookings: list[Booking] = []
    for row in fetch_table(url, key, booking_table):
        parsed = parse_booking(row)
        if parsed:
            bookings.append(parsed)
    flights: list[Flight] = []
    for row in fetch_table(url, key, flight_table):
        parsed = parse_flight(row)
        if parsed:
            flights.append(parsed)
    return bookings, flights
