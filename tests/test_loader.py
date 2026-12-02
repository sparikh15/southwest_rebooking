import json
import sys
import unittest
from datetime import timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from supabase_loader import fetch_table, parse_booking, parse_flight  # noqa: E402

UTC = timezone.utc


class LoaderTests(unittest.TestCase):
    def test_timestamptz_and_real_types(self):
        parsed_booking = parse_booking({
            "booking_id": "BKG-1", "party_size": 4, "origin_airport": "DEN",
            "destination_airport": "HOU", "earliest_acceptable_departure": "2026-11-18T12:00:00+00:00",
            "cancellation_time": "2026-11-17T09:00:00+00:00", "waiver_eligible": True,
        })
        self.assertIsNotNone(parsed_booking)
        self.assertEqual(parsed_booking.earliest_acceptable_departure.tzinfo, UTC)

        parsed_flight = parse_flight({
            "flight_no": "WN1", "origin_airport": "DEN", "destination_airport": "HOU",
            "departure_datetime": "2026-11-19T01:30:00+00:00", "open_seats_total": "4",
            "open_seats_adjacent_max": "3", "flight_status": "scheduled", "weather_risk_flag": False,
        })
        self.assertIsNotNone(parsed_flight)
        self.assertEqual(parsed_flight.open_seats_total, 4)

    def test_supabase_pagination(self):
        pages = [[{"flight_no": f"WN{i}"} for i in range(1000)], [{"flight_no": "WN1000"}]]

        def fake_urlopen(request, timeout):
            page = pages.pop(0)

            class Response:
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self):
                    return json.dumps(page).encode("utf-8")

            return Response()

        with patch("supabase_loader.urlopen", side_effect=fake_urlopen):
            rows = fetch_table("https://example.supabase.co", "key", "open_booking")
        self.assertEqual(len(rows), 1001)

    def test_null_required_rows_are_skipped(self):
        self.assertIsNone(parse_booking({"booking_id": "X", "party_size": None}))
        self.assertIsNone(parse_flight({"flight_no": "WN1", "open_seats_total": None}))

    def test_failed_query_raises_clear_error(self):
        def fake_urlopen(request, timeout):
            raise TimeoutError("timed out")

        with patch("supabase_loader.urlopen", side_effect=fake_urlopen):
            with self.assertRaisesRegex(RuntimeError, "Supabase query failed.*open_booking"):
                fetch_table("https://example.supabase.co", "key", "open_booking")


if __name__ == "__main__":
    unittest.main()