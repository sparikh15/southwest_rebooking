from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from suggest_rebooking import Booking, Flight

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterError(RuntimeError):
    pass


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


def parse_model_json(text: str) -> dict[str, Any]:
    parsed = json.loads(strip_code_fences(text))
    if not isinstance(parsed, dict):
        raise ValueError("model reply is not a JSON object")
    return parsed


class OpenRouterClient:
    def __init__(self, api_key: str, model: str, timeout: float = 15.0, base_url: str = OPENROUTER_URL, prompt_path: Optional[Path | str] = None):
        if not api_key:
            raise OpenRouterError("OPENROUTER_API_KEY is required")
        if not model:
            raise OpenRouterError("OPENROUTER_MODEL is required")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.base_url = base_url
        self.prompt_path = Path(prompt_path) if prompt_path else Path(__file__).with_name("BUILD_PROMPT.md")

    def pick(self, booking: Booking, candidates: Iterable[Flight], oracle_type: str) -> dict[str, Any]:
        candidate_rows = []
        for flight in candidates:
            candidate_rows.append({
                "flight_no": flight.flight_no,
                "departure": flight.departure_datetime.isoformat(),
                "open_seats_total": flight.open_seats_total,
                "open_seats_adjacent_max": flight.open_seats_adjacent_max,
                "status": flight.flight_status,
                "weather_flag": flight.weather_risk_flag,
            })
        try:
            system_context = self.prompt_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise OpenRouterError(f"Unable to read prompt file: {type(exc).__name__}") from exc

        runtime_context = {
            "booking": {
                "booking_id": booking.booking_id,
                "party_size": booking.party_size,
                "origin": booking.origin_airport,
                "destination": booking.destination_airport,
                "earliest_acceptable_departure": booking.earliest_acceptable_departure.isoformat(),
            },
            "oracle_result": oracle_type,
            "candidate_flights": candidate_rows,
            "required_shape": {"result": "SINGLE FLIGHT or SPLIT PARTY", "legs": [{"flight_no": "text", "passengers": 1}], "reason": "text"},
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_context + "\n\nDo not include passenger names or other PII. Return JSON only."},
                {"role": "user", "content": json.dumps(runtime_context, separators=(",", ":"))},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        last_error: Optional[BaseException] = None
        for attempt in range(2):
            try:
                request = Request(self.base_url, data=json.dumps(payload).encode("utf-8"), headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "HTTP-Referer": "",
                    "X-Title": "Southwest Rebooking Rules Engine",
                }, method="POST")
                with urlopen(request, timeout=self.timeout) as response:
                    body = json.loads(response.read().decode("utf-8"))
                content = body["choices"][0]["message"]["content"]
                return parse_model_json(content)
            except (HTTPError, URLError, TimeoutError) as exc:
                raise OpenRouterError(f"OpenRouter transport failed: {type(exc).__name__}")
            except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError) as exc:
                last_error = exc
        raise OpenRouterError(f"OpenRouter JSON parsing failed: {type(last_error).__name__}")


def create_openrouter_client(file_values: Optional[Mapping[str, str]] = None) -> Optional[OpenRouterClient]:
    from supabase_loader import env_value, load_env_file
    values = file_values or load_env_file()
    key = env_value("OPENROUTER_API_KEY", values)
    model = env_value("OPENROUTER_MODEL", values)
    if not key or not model:
        return None
    timeout_value = env_value("OPENROUTER_TIMEOUT", values)
    try:
        timeout = float(timeout_value) if timeout_value else 15.0
    except ValueError:
        timeout = 15.0
    return OpenRouterClient(key, model, timeout=timeout)
