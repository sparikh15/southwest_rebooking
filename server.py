"""HTTP server for the agent page (standard library only), on http://localhost:PORT (default 8000).

  GET  /api/bookings                 waiting list, newest cancellation first, one suggestion per row
  GET  /api/bookings/<id>            one row; starts that booking's timing clock on the first open
  POST /api/bookings/<id>/confirm    records the agent's decision (it never books a flight)

Every other path serves the built page from web/dist. Errors are JSON {"error", "code"} and never
contain a key or URL. All logic lives in rebooking_service.py.
"""
from __future__ import annotations

import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from rebooking_service import RebookingService, ServiceError

DIST = Path(__file__).resolve().parent / "web" / "dist"
ROUTE = re.compile(r"^/api/bookings(?:/(?P<id>[^/]+)(?P<confirm>/confirm)?)?/?$")


def make_handler(service: RebookingService, dist: Path = DIST) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "rebooking"

        def log_message(self, fmt: str, *args: Any) -> None:  # method, path and status only
            status = args[1] if len(args) > 1 else ""
            print(f"{self.command} {urlparse(self.path).path} -> {status}")

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path.startswith("/api/"):
                self._api("GET", path)
            else:
                self._static(path)

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))  # body is not used
            path = urlparse(self.path).path
            if path.startswith("/api/"):
                self._api("POST", path)
            else:
                self._send_json(405, {"error": "Method not allowed.", "code": "method"})

        def _api(self, method: str, path: str) -> None:
            match = ROUTE.match(path)
            if not match:
                return self._send_json(404, {"error": "Unknown API path.", "code": "not_found"})
            booking_id = unquote(match["id"]) if match["id"] else None
            try:
                if method == "GET" and booking_id is None:
                    return self._send_json(200, {"bookings": service.list_bookings()})
                if method == "GET" and not match["confirm"]:
                    return self._send_json(200, {"booking": service.get_booking(booking_id)})
                if method == "POST" and booking_id and match["confirm"]:
                    return self._send_json(200, service.confirm(booking_id))
                return self._send_json(405, {"error": "Method not allowed.", "code": "method"})
            except ServiceError as exc:
                return self._send_json(exc.status, {"error": exc.message, "code": exc.code})
            except Exception as exc:  # never echo internals, which could hold a URL
                print(f"Unexpected error: {type(exc).__name__}")
                return self._send_json(500, {"error": "Unexpected server error.", "code": "internal"})

        def _static(self, path: str) -> None:
            root = dist.resolve()
            target = (root / unquote(path).lstrip("/")).resolve()
            if root not in target.parents or not target.is_file():
                target = root / "index.html"  # single page: every other path gets the page
            if not target.is_file():
                return self._send(404, "text/plain; charset=utf-8",
                                  b"web/dist not found. Run `npm run build` in web/, or use the dev server on :5173.")
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self._send(200, content_type, target.read_bytes())

        def _send_json(self, status: int, body: Any) -> None:
            self._send(status, "application/json", json.dumps(body).encode("utf-8"), no_store=True)

        def _send(self, status: int, content_type: str, data: bytes, no_store: bool = False) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if no_store:
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

    return Handler


def main() -> None:
    from config import load_settings
    from openrouter_client import model_client
    from supabase_loader import SupabaseSource

    settings = load_settings()
    service = RebookingService(lambda: SupabaseSource.from_settings(settings), model_client(settings),
                               settings.openrouter_timeout)
    httpd = ThreadingHTTPServer(("127.0.0.1", settings.port), make_handler(service))
    model = settings.openrouter_model if settings.model_configured else "not configured, rules only"
    print(f"Rebooking API on http://localhost:{settings.port} (model: {model})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
