"""HTTP round trips against a real server on a free port: routes, status codes, no secrets in responses."""
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from fixtures import FAMILY, HOU, CountingModel, FakeSource, booking, make_service
from server import make_handler

FAKE_KEY = "test-supabase-key-value"


class HttpTests(unittest.TestCase):
    """Real HTTP round trips against a server on a free port."""

    def setUp(self):
        self.source = FakeSource([FAMILY, booking("SOLO", 1, "2026-11-17T00:00:00Z", name="Pat Solo")], HOU)
        self.source.key = FAKE_KEY  # present on the server side only
        service = make_service(self.source, CountingModel())
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def call(self, path, method="GET"):
        request = Request(self.base + path, method=method, data=b"" if method == "POST" else None)
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8")
        except HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def assert_clean(self, body):
        for secret in (FAKE_KEY, "supabase.co", "openrouter.ai", "Bearer", "sk-or-", "eyJ"):
            self.assertNotIn(secret, body)
        # the passenger name appears only as the lead_passenger_name value
        data = json.loads(body)
        rows = data.get("bookings") or ([data["booking"]] if "booking" in data else [])
        for row in rows:
            rest = json.dumps({k: v for k, v in row.items() if k != "lead_passenger_name"})
            self.assertNotIn("Nkemelu", rest)
            self.assertNotIn("Pat Solo", rest)
        if not rows:
            self.assertNotIn("Nkemelu", body)

    def test_endpoints(self):
        status, body = self.call("/api/bookings")
        self.assertEqual(status, 200)
        self.assert_clean(body)
        self.assertEqual(len(json.loads(body)["bookings"]), 2)

        status, body = self.call("/api/bookings/BKG-10023")
        self.assertEqual(status, 200)
        self.assert_clean(body)

        status, body = self.call("/api/bookings/BKG-10023/confirm", "POST")
        self.assertEqual(status, 200)
        self.assert_clean(body)

        status, body = self.call("/api/bookings/BKG-10023/confirm", "POST")
        self.assertEqual(status, 409)
        self.assert_clean(body)

        status, body = self.call("/api/bookings/NOPE")
        self.assertEqual(status, 404)

    def test_load_failure_returns_a_plain_error_without_secrets(self):
        def broken():
            raise RuntimeError("Supabase query failed for table 'open_booking': HTTP 401 Unauthorized")
        self.source.load = broken
        status, body = self.call("/api/bookings")
        self.assertEqual(status, 502)
        self.assertIn("HTTP 401", json.loads(body)["error"])
        self.assert_clean(body)


if __name__ == "__main__":
    unittest.main()
