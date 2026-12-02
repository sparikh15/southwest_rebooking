"""The model step: OpenRouter chooses one option id from options the rules engine already built.

The instructions are a fixed prompt in this file (docs/BUILD_PROMPT.md is never read at runtime).
The model receives booking facts and the options, and nothing about the passengers.
"""
from __future__ import annotations

import json
from typing import Any, Optional
from urllib.request import Request, urlopen

from config import Settings
from http_errors import describe
from suggest_rebooking import Booking, ModelClient, Option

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


def model_payload(booking: Booking, options: list[Option]) -> dict[str, Any]:
    """What the model sees: five booking facts and the options. Never a name or any other booking field."""
    return {
        "booking": {
            "booking_id": booking.booking_id,
            "party_size": booking.party_size,
            "origin": booking.origin_airport,
            "destination": booking.destination_airport,
            "earliest_acceptable_departure": booking.earliest_acceptable_departure.isoformat(),
        },
        "options": options,
    }


def strip_code_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text.strip()


def pick_with_openrouter(booking: Booking, options: list[Option], api_key: str,
                         model: str, timeout: float = 15.0) -> dict[str, Any]:
    """The model's JSON reply. Raises RuntimeError with a short reason on any failure."""
    body = {
        "model": model,
        "temperature": 0,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": json.dumps(model_payload(booking, options), separators=(",", ":"))}],
    }
    request = Request(OPENROUTER_URL, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            reply = json.loads(response.read().decode("utf-8"))
        parsed = json.loads(strip_code_fences(reply["choices"][0]["message"]["content"]))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:  # OSError covers HTTP errors and timeouts
        raise RuntimeError(f"OpenRouter call failed: {describe(exc)}") from None
    if not isinstance(parsed, dict):
        raise RuntimeError("OpenRouter reply was not a JSON object")
    return parsed


def model_client(settings: Settings) -> Optional[ModelClient]:
    """A callable for suggest(), or None when OPENROUTER_API_KEY or OPENROUTER_MODEL is not set."""
    if not settings.model_configured:
        return None
    key, model, timeout = settings.openrouter_api_key, settings.openrouter_model, settings.openrouter_timeout
    return lambda booking, options: pick_with_openrouter(booking, options, key, model, timeout)
