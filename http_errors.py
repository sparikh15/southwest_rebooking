"""Turn a failed HTTP call into a short, real reason that is safe to show.

The text never includes the request URL (it can carry the Supabase project id) or any header (they
carry keys). It does include the HTTP status and the service's own error message, because "HTTP 401
User not found" is what lets someone fix the problem.
"""
from __future__ import annotations

import json
import socket
from urllib.error import HTTPError, URLError

MAX_MESSAGE = 160


def describe(exc: BaseException) -> str:
    if isinstance(exc, HTTPError):
        message = _service_message(exc)
        return f"HTTP {exc.code} {message or exc.reason}".strip()
    if isinstance(exc, (TimeoutError, socket.timeout)) or "timed out" in str(exc):
        return "timed out"
    if isinstance(exc, URLError):
        return f"network error: {exc.reason}"
    if isinstance(exc, ValueError):
        return "response was not valid JSON"
    if isinstance(exc, (KeyError, IndexError, TypeError)):
        return "response did not have the expected shape"
    return type(exc).__name__


def _service_message(exc: HTTPError) -> str:
    """Supabase answers {"message": ...}; OpenRouter answers {"error": {"message": ...}}."""
    try:
        body = json.loads(exc.read().decode("utf-8") or "{}")
    except Exception:
        return ""
    if not isinstance(body, dict):
        return ""
    error = body.get("error")
    message = error.get("message") if isinstance(error, dict) else body.get("message") or body.get("hint")
    return str(message or "")[:MAX_MESSAGE]
