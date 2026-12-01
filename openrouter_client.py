from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from suggest_rebooking import Booking, Flight

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:] if lines[0].startswith("```") else lines
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def pick_with_openrouter(
    booking: Booking,
    options: list[dict[str, Any]],
    api_key: str,
    model: str,
    timeout: float = 15.0,
    prompt_path: Optional[Path | str] = None,
) -> dict[str, Any]:
    prompt_file = Path(prompt_path) if prompt_path else Path(__file__).with_name("BUILD_PROMPT.md")
    try:
        system_context = prompt_file.read_text(encoding="utf-8")
        option_rows = []
        for option in options:
            legs = []
            for leg in option["legs"]:
                legs.append({
                    "flight_no": leg["flight_no"],
                    "departure": leg["departure"],
                    "open_seats_total": leg["open_seats_total"],
                    "open_seats_adjacent_max": leg["open_seats_adjacent_max"],
                    "status": leg["status"],
                    "weather_risk_flag": leg["weather_risk_flag"],
                })
            option_rows.append({"id": option["id"], "type": option["type"], "legs": legs})
        runtime_context = {
            "booking": {
                "booking_id": booking.booking_id,
                "party_size": booking.party_size,
                "origin": booking.origin_airport,
                "destination": booking.destination_airport,
                "earliest_acceptable_departure": booking.earliest_acceptable_departure.isoformat(),
            },
            "options": option_rows,
        }
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_context + "\n\nReturn JSON only: {\"option_id\":<int>,\"reason\":\"<short>\"}. Do not include passenger names or PII."},
                {"role": "user", "content": json.dumps(runtime_context, separators=(",", ":"))},
            ],
            "temperature": 0,
        }
        request = Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(payload).encode("utf-8"), headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }, method="POST")
        with urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        text = strip_code_fences(content)
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("model reply is not a JSON object")
        return parsed
    except (OSError, HTTPError, URLError, TimeoutError, json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"OpenRouter model call failed: {type(exc).__name__}") from exc


def create_openrouter_config(file_values: Optional[Mapping[str, str]] = None) -> Optional[tuple[str, str, float]]:
    from supabase_loader import env_value, load_env_file
    values = file_values or load_env_file()
    api_key = env_value("OPENROUTER_API_KEY", values)
    model = env_value("OPENROUTER_MODEL", values)
    if not api_key or not model:
        return None
    timeout_value = env_value("OPENROUTER_TIMEOUT", values)
    try:
        timeout = float(timeout_value) if timeout_value else 15.0
    except ValueError:
        timeout = 15.0
    return api_key, model, timeout
