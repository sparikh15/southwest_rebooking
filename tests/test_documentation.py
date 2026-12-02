"""R13: documentation line and split cross-reference notes, shown before Confirm and stored with it."""
import unittest
from dataclasses import replace

from fixtures import FAMILY, HOU, FakeSource, booking, make_service
from documentation import documentation_line, split_notes

LEGS = [{"flight_no": "WN1046", "departure_datetime": "2026-11-19T07:20:00+00:00", "passengers": 3},
        {"flight_no": "WN1020", "departure_datetime": "2026-11-18T14:50:00+00:00", "passengers": 1}]


class TextTests(unittest.TestCase):
    def test_documentation_line_only_for_waiver_eligible_bookings(self):
        self.assertEqual(documentation_line(FAMILY), "STORM WAIVER DEN NOV26 BKG-10023")
        self.assertIsNone(documentation_line(replace(FAMILY, waiver_eligible=False)))

    def test_each_split_note_points_to_the_rest_of_the_party(self):
        notes = split_notes(replace(FAMILY, cancelled_flight_no="WN0999"), LEGS)
        self.assertEqual([n["flight_no"] for n in notes], ["WN1046", "WN1020"])
        first, second = notes[0]["text"], notes[1]["text"]
        self.assertIn("PARTY SPLIT BKG-10023, party of 4.", first)
        self.assertIn("This flight WN1046 2026-11-19T07:20:00+00:00: 3 passengers including the lead passenger.", first)
        self.assertIn("Rest of party: 1 passenger on WN1020 departing 2026-11-18T14:50:00+00:00.", first)
        self.assertIn("This flight WN1020 2026-11-18T14:50:00+00:00: 1 passenger.", second)
        self.assertIn("Rest of party: 3 passengers including the lead passenger on WN1046 departing", second)
        for text in (first, second):
            self.assertIn("Reason: no flight had 4 seats side by side.", text)
            self.assertIn("Original flight WN0999 (cancelled).", text)
            self.assertNotIn("Nkemelu", text)  # names stay in their own field

    def test_no_notes_unless_split(self):
        self.assertEqual(split_notes(FAMILY, LEGS[:1]), [])


class RowAndConfirmationTests(unittest.TestCase):
    def test_split_row_shows_and_confirmation_stores_the_same_text(self):
        source = FakeSource([FAMILY], HOU)
        svc = make_service(source)
        shown = svc.list_bookings()[0]["suggestion"]
        self.assertEqual(shown["documentation_line"], "STORM WAIVER DEN NOV26 BKG-10023")
        self.assertEqual(len(shown["notes"]), 2)
        svc.confirm("BKG-10023")
        stored = source.inserted[0]
        self.assertEqual(stored["documentation_line"], shown["documentation_line"])
        self.assertEqual(stored["notes"], shown["notes"])

    def test_single_flight_and_not_covered(self):
        solo = booking("SOLO", 1, "2026-11-17T00:00:00Z", waiver=False)
        source = FakeSource([solo], HOU)
        svc = make_service(source)
        shown = svc.list_bookings()[0]["suggestion"]
        self.assertEqual((shown["documentation_line"], shown["notes"]), (None, []))
        svc.confirm("SOLO")
        self.assertEqual((source.inserted[0]["documentation_line"], source.inserted[0]["notes"]), (None, []))

    def test_nothing_to_record_without_an_option(self):
        none = booking("NONE", 2, "2026-11-17T00:00:00Z", route=("DEN", "XXX"))
        shown = make_service(FakeSource([none], HOU)).list_bookings()[0]["suggestion"]
        self.assertEqual((shown["documentation_line"], shown["notes"]), (None, []))


if __name__ == "__main__":
    unittest.main()
