"""OpenRouter call: the model chooses one option id from options the rules engine already approved."""
from __future__ import annotations

import json
import socket
from typing import Any, Callable, Mapping, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from suggest_rebooking import Booking

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

SYSTEM_PROMPT = (
    "You help a contact-center agent choose how to rebook a customer whose flight was cancelled by a storm. "
    "You receive the booking and a list of options. Every option is already valid; do not check or change them. "
    "Choose exactly one option id from the list.\n"
    "How to choose:\n"
    "1. Prefer the option where the whole party is on its way soonest (the latest departure among its legs is earliest).\n"
    "2. Among options whose latest departures are within 6 hours of each other, prefer options with no delayed "
    "leg and no weather_risk_flag.\n"
    "3. If still tied, choose the lowest id.\n"
    'Reply with JSON only, no other text: {"option_id": <int>, "reason": "<one short sentence>"}'
)


def strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text.strip()


def pick_with_openrouter(booking: Booking, options: list[dict[str, Any]], api_key: str,
                         model: str, timeout: float = 15.0) -> dict[str, Any]:
    """Return the model's JSON reply. Raises RuntimeError on any failure; the caller falls back to the rules."""
    # Booking facts and options only. Never the passenger name or any other booking field.
    user = {
        "booking": {
            "booking_id": booking.booking_id,
            "party_size": booking.party_size,
            "origin": booking.origin_airport,
            "destination": booking.destination_airport,
            "earliest_acceptable_departure": booking.earliest_acceptable_departure.isoformat(),
        },
        "options": options,  # ids, types and flight facts only; no passenger names
    }
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": json.dumps(user, separators=(",", ":"))}],
    }
    request = Request(OPENROUTER_URL, data=json.dumps(payload).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        parsed = json.loads(strip_code_fences(body["choices"][0]["message"]["content"]))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:  # OSError covers URLError, HTTPError, timeouts
        raise RuntimeError(f"OpenRouter call failed: {_describe(exc)}") from None
    if not isinstance(parsed, dict):
        raise RuntimeError("OpenRouter reply was not a JSON object")
    return parsed


def _describe(exc: BaseException) -> str:
    """A short, real reason (HTTP status and OpenRouter's message). Never the key or the request."""
    if isinstance(exc, HTTPError):
        message = ""
        try:
            message = str(json.loads(exc.read().decode("utf-8"))["error"]["message"])[:120]
        except Exception:
            pass
        return f"HTTP {exc.code} {message or exc.reason}".strip()
    if isinstance(exc, (TimeoutError, socket.timeout)) or "timed out" in str(exc):
        return "timed out"
    if isinstance(exc, URLError):
        return f"network error: {exc.reason}"
    if isinstance(exc, ValueError):
        return "reply was not valid JSON"
    if isinstance(exc, (KeyError, IndexError, TypeError)):
        return "reply had no message content"
    return type(exc).__name__


def create_openrouter_config(file_values: Optional[Mapping[str, str]] = None) -> Optional[tuple[str, str, float]]:
    """(api_key, model, timeout), or None when the key or model is not set."""
    from supabase_loader import env_value, load_env_file
    values = file_values or load_env_file()
    api_key = env_value("OPENROUTER_API_KEY", values)
    model = env_value("OPENROUTER_MODEL", values)
    if not api_key or not model:
        return None
    try:
        timeout = float(env_value("OPENROUTER_TIMEOUT", values) or 15.0)
    except ValueError:
        timeout = 15.0
    return api_key, model, timeout

def model_client_from_env() -> Optional[Callable[[Booking, list], dict]]:
    """A callable for suggest(), or None when OpenRouter is not configured."""
    config = create_openrouter_config()
    if not config:
        return None
    api_key, model, timeout = config
    return lambda booking, options: pick_with_openrouter(booking, options, api_key, model, timeout)


def model_timeout() -> float:
    config = create_openrouter_config()
    return config[2] if config else 15.0
