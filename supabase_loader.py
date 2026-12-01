from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional
from urllib.parse import quote
from urllib.request import Request, urlopen

from suggest_rebooking import Booking, Flight, parse_booking, parse_flight

def env_value(name: str, file_values: Optional[Mapping[str, str]] = None) -> Optional[str]:
    value = os.getenv(name)
    if value:
        return value
    if file_values:
        return file_values.get(name)
    return None


class SupabaseClient:
    def __init__(self, url: str, key: str, timeout: float = 20.0):
        self.url = url.rstrip("/")
        self.key = key
        self.timeout = timeout

    def fetch_table(self, table: str, page_size: int = 1000) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            start = offset
            end = offset + page_size - 1
            url = f"{self.url}/rest/v1/{quote(table, safe='')}?select=*&limit={page_size}&offset={offset}"
            request = Request(url, headers={
                "apikey": self.key,
                "Authorization": f"Bearer {self.key}",
                "Accept": "application/json",
                "Range": f"{start}-{end}",
            })
            with urlopen(request, timeout=self.timeout) as response:
                page = json.loads(response.read().decode("utf-8") or "[]")
            if not isinstance(page, list):
                raise RuntimeError("Supabase returned an invalid response")
            rows.extend(page)
            if len(page) < page_size:
                break
            offset += page_size
        return rows


def create_supabase_client(file_values: Optional[Mapping[str, str]] = None) -> SupabaseClient:
    values = file_values if file_values is not None else load_env_file()
    url = env_value("SUPABASE_URL", values)
    key = env_value("SUPABASE_KEY", values) or env_value("SUPABASE_ANON_KEY", values)
    if not url or not key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_KEY (or SUPABASE_ANON_KEY) are required")
    return SupabaseClient(url, key)


def load_supabase(client: SupabaseClient, booking_table: str, flight_table: str) -> tuple[list[Booking], list[Flight]]:
    bookings: list[Booking] = []
    for row in client.fetch_table(booking_table):
        parsed = parse_booking(row)
        if parsed:
            bookings.append(parsed)
    flights: list[Flight] = []
    for row in client.fetch_table(flight_table):
        parsed = parse_flight(row)
        if parsed:
            flights.append(parsed)
    return bookings, flights


def get_table_names(file_values: Optional[Mapping[str, str]] = None) -> tuple[str, str]:
    values = file_values if file_values is not None else load_env_file()
    bookings = env_value("CANCELLED_BOOKINGS_TABLE", values) or env_value("SUPABASE_BOOKINGS_TABLE", values) or "cancelled_booking"
    flights = env_value("OPEN_SEATS_TABLE", values) or env_value("SUPABASE_FLIGHTS_TABLE", values) or "open_booking"
    return bookings, flights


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
