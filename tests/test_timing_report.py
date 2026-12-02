"""timing_report.format_report: one line per itinerary, the average, and the two flags."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from timing_report import format_report  # noqa: E402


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
