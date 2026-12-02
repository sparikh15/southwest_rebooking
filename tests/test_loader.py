import io
import json
import sys
import unittest
from datetime import timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from supabase_loader import (DuplicateRow, SupabaseSource, fetch_table, insert_row,  # noqa: E402
                             parse_booking, parse_flight)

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


class LoaderAdditionsTests(unittest.TestCase):
    BASE = {"booking_id": "B", "party_size": 2, "origin_airport": "DEN", "destination_airport": "HOU",
            "earliest_acceptable_departure": "2026-11-18T10:30:00+00:00",
            "cancellation_time": "2026-11-16T08:00:00+00:00", "waiver_eligible": "true",
            "lead_passenger_name": " A. Nkemelu ", "fare_class": "Anytime", "cancelled_flight_no": "WN0999"}

    def test_new_fields_are_read_and_times_keep_their_stored_text(self):
        b = parse_booking(self.BASE)
        self.assertEqual((b.lead_passenger_name, b.waiver_eligible, b.fare_class), ("A. Nkemelu", True, "Anytime"))
        self.assertEqual(b.earliest_text, "2026-11-18T10:30:00+00:00")
        self.assertEqual(b.cancelled_flight_no, "WN0999")

    def test_rows_missing_waiver_or_cancellation_time_are_skipped(self):
        for field in ("waiver_eligible", "cancellation_time"):
            self.assertIsNone(parse_booking({**self.BASE, field: None}))
        self.assertIsNotNone(parse_booking({**self.BASE, "lead_passenger_name": None, "fare_class": None}))

    def test_errors_give_the_reason_but_never_the_url_or_key(self):
        url = "https://secretproject.supabase.co"

        def fail(request, timeout):
            raise HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b'{"message":"Invalid API key"}'))

        with patch("supabase_loader.urlopen", side_effect=fail):
            with self.assertRaises(RuntimeError) as raised:
                fetch_table(url, "the-key", "open_booking")
        message = str(raised.exception)
        self.assertIn("HTTP 401", message)
        self.assertIn("Invalid API key", message)
        self.assertNotIn("secretproject", message)
        self.assertNotIn("the-key", message)
        self.assertIsNone(raised.exception.__cause__)

    def test_missing_confirmations_table_says_how_to_fix_it(self):
        def missing(request, timeout):
            raise HTTPError(request.full_url, 404, "Not Found", {},
                            io.BytesIO(b'{"message":"Could not find the table in the schema cache"}'))

        source = SupabaseSource("https://secretproject.supabase.co", "the-key", "b", "f", "rebooking_confirmation")
        with patch("supabase_loader.urlopen", side_effect=missing):
            with self.assertRaises(RuntimeError) as raised:
                source.load_confirmations()
        self.assertIn("rebooking_confirmation.sql", str(raised.exception))
        self.assertNotIn("secretproject", str(raised.exception))

    def test_missing_confirmation_columns_say_how_to_fix_it(self):
        def missing_column(request, timeout):
            raise HTTPError(request.full_url, 400, "Bad Request", {}, io.BytesIO(
                b'{"message":"Could not find the \'notes\' column of \'rebooking_confirmation\' in the schema cache"}'))

        source = SupabaseSource("https://secretproject.supabase.co", "the-key", "b", "f", "rebooking_confirmation")
        with patch("supabase_loader.urlopen", side_effect=missing_column):
            with self.assertRaises(RuntimeError) as raised:
                source.insert_confirmation({"booking_id": "B"})
        self.assertIn("migration", str(raised.exception))
        self.assertNotIn("secretproject", str(raised.exception))

    def test_insert_conflict_raises_duplicate_row(self):
        def conflict(request, timeout):
            raise HTTPError(request.full_url, 409, "Conflict", {}, io.BytesIO(b"{}"))

        with patch("supabase_loader.urlopen", side_effect=conflict):
            with self.assertRaises(DuplicateRow):
                insert_row("https://x.supabase.co", "k", "rebooking_confirmation", {"booking_id": "B"})


if __name__ == "__main__":
    unittest.main()