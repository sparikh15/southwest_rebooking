import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import check_no_secrets  # noqa: E402
from supabase_loader import DuplicateRow, fetch_table, insert_row, parse_booking  # noqa: E402
from timing_report import format_report  # noqa: E402


class SecretsTests(unittest.TestCase):
    def test_repository_has_no_secrets(self):
        findings = check_no_secrets.scan_files(check_no_secrets.repo_files())
        self.assertEqual(findings, [], "possible secrets in tracked files (values not shown)")

    def test_patterns(self):
        # built at runtime so this file never contains a match itself
        jwt = "ey" + "J" + "hbGciOiJIUzI1NiIsInR5cCI6"
        orkey = "sk-" + "or-" + "v1-0123456789abcdef"
        for text in (jwt, orkey, "SUPABASE_" + "KEY=abc", "OPENROUTER_API_" + "KEY = 'x'",
                     "VI" + "TE_SUPABASE_URL=x", "VI" + "TE_OPENROUTER_KEY=x"):
            self.assertTrue(check_no_secrets.scan_text(text), text[:8])
        for text in ("SUPABASE_KEY=", "OPENROUTER_API_KEY=", "a non-empty value after SUPABASE_KEY= or ...",
                     "env_value('SUPABASE_KEY', values)", "VITE_PORT=5173"):
            self.assertEqual(check_no_secrets.scan_text(text), [], text)

    def test_findings_never_include_the_value(self):
        hits = check_no_secrets.scan_text("x = 'sk-" + "or-" + "SECRETSECRETSECRET'")
        self.assertNotIn("SECRET", json.dumps(hits))


class LoaderAdditionsTests(unittest.TestCase):
    BASE = {"booking_id": "B", "party_size": 2, "origin_airport": "DEN", "destination_airport": "HOU",
            "earliest_acceptable_departure": "2026-11-18T10:30:00+00:00",
            "cancellation_time": "2026-11-16T08:00:00+00:00", "waiver_eligible": "true",
            "lead_passenger_name": " A. Nkemelu ", "fare_class": "Anytime"}

    def test_new_fields_are_read_and_times_keep_their_stored_text(self):
        b = parse_booking(self.BASE)
        self.assertEqual((b.lead_passenger_name, b.waiver_eligible, b.fare_class), ("A. Nkemelu", True, "Anytime"))
        self.assertEqual(b.earliest_text, "2026-11-18T10:30:00+00:00")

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
        from supabase_loader import SupabaseSource

        def missing(request, timeout):
            raise HTTPError(request.full_url, 404, "Not Found", {},
                            io.BytesIO(b'{"message":"Could not find the table in the schema cache"}'))

        source = SupabaseSource("https://secretproject.supabase.co", "the-key", "b", "f", "rebooking_confirmation")
        with patch("supabase_loader.urlopen", side_effect=missing):
            with self.assertRaises(RuntimeError) as raised:
                source.load_confirmations()
        self.assertIn("rebooking_confirmation.sql", str(raised.exception))
        self.assertNotIn("secretproject", str(raised.exception))

    def test_insert_conflict_raises_duplicate_row(self):
        def conflict(request, timeout):
            raise HTTPError(request.full_url, 409, "Conflict", {}, io.BytesIO(b"{}"))

        with patch("supabase_loader.urlopen", side_effect=conflict):
            with self.assertRaises(DuplicateRow):
                insert_row("https://x.supabase.co", "k", "rebooking_confirmation", {"booking_id": "B"})


class TimingReportTests(unittest.TestCase):
    def test_lines_average_and_flags(self):
        report = format_report([
            {"booking_id": "B1", "confirmed_at": "2026-11-18T09:01:00+00:00", "elapsed_seconds": 250},
            {"booking_id": "B2", "confirmed_at": "2026-11-18T09:02:00+00:00", "elapsed_seconds": 600},
            {"booking_id": "B3", "confirmed_at": "2026-11-18T09:03:00+00:00", "elapsed_seconds": 380},
        ]).splitlines()
        self.assertEqual(report[:3], ["B1  04:10", "B2  10:00", "B3  06:20"])
        self.assertEqual(report[3], "Average  06:50 over 3 itineraries")
        self.assertEqual(report[4:], ["FLAG: B2 took more than 9 minutes"])

    def test_average_of_seven_minutes_is_flagged(self):
        report = format_report([{"booking_id": "B1", "confirmed_at": "x", "elapsed_seconds": 420}])
        self.assertIn("FLAG: the average is 7 minutes or more", report)
        self.assertNotIn("more than 9", report)

    def test_untimed_rows_are_listed_but_not_averaged(self):
        report = format_report([{"booking_id": "B1", "confirmed_at": "x", "elapsed_seconds": None}])
        self.assertIn("not timed", report)
        self.assertIn("No timed itineraries", report)


if __name__ == "__main__":
    unittest.main()
