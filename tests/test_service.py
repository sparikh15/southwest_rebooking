"""RebookingService: waiting list, suggestions, rule invariants, Confirm and timing."""
import random
import threading
import unittest

from fixtures import (FAMILY, HOU, VALID_STATUSES, Clock, CountingModel, FakeSource, booking, flight,
                      make_service)
from suggest_rebooking import effective_flights, in_waiver_window


class WaitingListTests(unittest.TestCase):
    def test_newest_cancellation_first_and_confirmed_excluded(self):
        source = FakeSource([
            booking("OLD", 1, "2026-11-15T08:00:00Z"),
            booking("NEW", 1, "2026-11-17T08:00:00Z"),
            booking("MID", 1, "2026-11-16T08:00:00Z"),
            booking("DONE", 1, "2026-11-18T08:00:00Z"),
        ], HOU, [{"booking_id": "DONE", "legs": []}])
        rows = make_service(source).list_bookings()
        self.assertEqual([r["booking_id"] for r in rows], ["NEW", "MID", "OLD"])

    def test_every_row_has_exactly_one_suggestion_with_a_valid_status(self):
        source = FakeSource([FAMILY, booking("SOLO", 1, "2026-11-17T00:00:00Z"),
                             booking("NONE", 2, "2026-11-17T01:00:00Z", route=("DEN", "XXX"))], HOU)
        for row in make_service(source).list_bookings():
            self.assertIsInstance(row["suggestion"], dict)
            self.assertIn(row["suggestion"]["suggestion_status"], VALID_STATUSES)
        statuses = {r["booking_id"]: r["suggestion"]["suggestion_status"] for r in make_service(source).list_bookings()}
        self.assertEqual(statuses, {"BKG-10023": "split_party_confirm", "SOLO": "ready_to_confirm",
                                    "NONE": "no_option_found"})

    def test_bkg_10023_is_three_on_wn1046_with_the_lead_and_one_on_wn1020(self):
        for model in (None, CountingModel()):
            row = make_service(FakeSource([FAMILY], HOU), model).list_bookings()[0]
            s = row["suggestion"]
            self.assertEqual(row["party_size"], 4)
            self.assertEqual(row["lead_passenger_name"], "A. Nkemelu")
            self.assertEqual(s["suggestion_status"], "split_party_confirm")
            self.assertEqual([(l["flight_no"], l["passengers"]) for l in s["legs"]], [("WN1046", 3), ("WN1020", 1)])
            self.assertEqual(s["legs"][0]["departure_datetime"], "2026-11-19T07:20:00+00:00")
            self.assertTrue(any("no child travels without an adult" in w for w in s["warnings"]))

    def test_no_option_row_explains_why(self):
        b = booking("NONE", 4, "2026-11-17T00:00:00Z")
        flights = [flight("CXL", "2026-11-19T07:00:00Z", 9, 9, status="cancelled"),
                   flight("EARLY", "2026-11-18T07:00:00Z", 9, 9),
                   flight("LATE", "2026-11-25T07:00:00Z", 9, 9),
                   flight("TWO", "2026-11-19T09:00:00Z", 2, 2)]
        row = make_service(FakeSource([b], flights), CountingModel()).list_bookings()[0]
        s = row["suggestion"]
        self.assertEqual(s["suggestion_status"], "no_option_found")
        self.assertEqual(s["legs"], [])
        self.assertEqual(s["rejections"]["cancelled"], 1)
        self.assertEqual(s["rejections"]["before_earliest"], 1)
        self.assertEqual(s["rejections"]["outside_waiver_window"], 1)
        self.assertEqual(s["rejections"]["valid_but_too_few_seats_together"], 1)

    def test_suggestions_are_cached_so_refresh_and_open_do_not_call_the_model_again(self):
        model = CountingModel()
        svc = make_service(FakeSource([FAMILY, booking("SOLO", 1, "2026-11-17T00:00:00Z")], HOU), model)
        svc.list_bookings()
        svc.list_bookings()
        svc.get_booking("BKG-10023")
        self.assertEqual(model.calls, 2)

    def test_slow_model_falls_back_to_labelled_rules_suggestion_within_the_timeout(self):
        release = threading.Event()

        def slow(b, options):
            release.wait(5)
            return {"option_id": 2, "reason": "late"}

        svc = make_service(FakeSource([FAMILY], HOU), slow, timeout=0.2)
        row = svc.list_bookings()[0]
        release.set()
        self.assertEqual(row["suggestion"]["source"], "rules_fallback")
        self.assertEqual(row["suggestion"]["fallback_note"], "Model unavailable, rules suggestion")
        self.assertEqual(row["suggestion"]["legs"][0]["flight_no"], "WN1046")


class InvariantTests(unittest.TestCase):
    def test_no_suggestion_breaks_the_rules(self):
        rng = random.Random(7)
        statuses = ["scheduled", "scheduled", "delayed", "cancelled"]
        flights = []
        for i in range(40):
            day = rng.randint(16, 26)
            total = rng.randint(0, 8)
            flights.append(flight(f"WN{2000 + i}", f"2026-11-{day:02d}T{rng.randint(5, 21):02d}:00:00Z",
                                  total, rng.randint(0, total), rng.choice(statuses), rng.random() < 0.3))
        bookings = [booking(f"B{i}", rng.randint(1, 6), f"2026-11-17T{i % 24:02d}:00:00Z",
                            earliest=f"2026-11-{rng.randint(16, 22):02d}T{rng.randint(0, 23):02d}:00:00Z",
                            waiver=rng.random() < 0.5) for i in range(40)]
        bookings.append(booking("B-NOROUTE", 2, "2026-11-16T00:00:00Z", route=("DEN", "XXX")))
        by_no = {f.flight_no: f for f in flights}
        rows = make_service(FakeSource(bookings, flights)).list_bookings()
        self.assertEqual(len(rows), 41)
        seen = set()
        for row in rows:
            b = next(x for x in bookings if x.booking_id == row["booking_id"])
            legs = row["suggestion"]["legs"]
            seen.add(row["suggestion"]["suggestion_status"])
            self.assertEqual(sum(l["passengers"] for l in legs), b.party_size if legs else 0)
            for leg in legs:
                f = by_no[leg["flight_no"]]
                self.assertGreaterEqual(f.departure_datetime, b.earliest_acceptable_departure)
                self.assertNotEqual(f.flight_status, "cancelled")
                self.assertGreaterEqual(f.open_seats_total, leg["passengers"])
                if leg["passengers"] > 1:
                    self.assertGreaterEqual(f.open_seats_adjacent_max, leg["passengers"])
                if b.waiver_eligible:
                    self.assertTrue(in_waiver_window(f.departure_datetime))
        self.assertEqual(seen, VALID_STATUSES)  # the random data exercises all three outcomes

    def test_effective_availability_subtracts_confirmed_passengers(self):
        confirmed = [{"booking_id": "X", "legs": [{"flight_no": "WN1046", "departure": "2026-11-19T07:20:00+00:00",
                                                   "passengers": 2}]}]
        f = {x.flight_no: x for x in effective_flights(HOU, confirmed)}
        self.assertEqual((f["WN1046"].open_seats_total, f["WN1046"].open_seats_adjacent_max), (1, 1))
        self.assertEqual((f["WN1020"].open_seats_total, f["WN1020"].open_seats_adjacent_max), (6, 2))


class ConfirmTests(unittest.TestCase):
    def test_confirm_removes_the_booking_and_a_second_confirm_is_rejected(self):
        source = FakeSource([FAMILY], HOU)
        svc = make_service(source)
        svc.list_bookings()
        result = svc.confirm("BKG-10023")
        self.assertTrue(result["confirmed"])
        self.assertEqual(source.inserted[0]["suggestion_status"], "split_party_confirm")
        self.assertEqual([(l["flight_no"], l["passengers"]) for l in source.inserted[0]["legs"]],
                         [("WN1046", 3), ("WN1020", 1)])
        self.assertEqual(svc.list_bookings(), [])
        with self.assertRaises(Exception) as raised:
            svc.confirm("BKG-10023")
        self.assertEqual((raised.exception.status, raised.exception.code), (409, "already_confirmed"))
        self.assertEqual(len(source.inserted), 1)

    def test_primary_key_conflict_is_reported_as_already_confirmed(self):
        source = FakeSource([FAMILY], HOU)
        svc = make_service(source)
        svc.list_bookings()
        source.load_confirmations = lambda: []  # another server confirmed it after our read
        source.confirmations.append({"booking_id": "BKG-10023", "legs": []})
        with self.assertRaises(Exception) as raised:
            svc.confirm("BKG-10023")
        self.assertEqual(raised.exception.code, "already_confirmed")

    def test_confirming_seats_already_used_returns_409_and_a_fresh_suggestion(self):
        other = booking("BKG-OTHER", 3, "2026-11-17T00:00:00Z")  # also wants the 3 seats together on WN1046
        source = FakeSource([FAMILY, other], HOU)
        svc = make_service(source)
        rows = {r["booking_id"]: r for r in svc.list_bookings()}
        self.assertEqual(rows["BKG-OTHER"]["suggestion"]["legs"][0]["flight_no"], "WN1046")
        svc.confirm("BKG-OTHER")
        with self.assertRaises(Exception) as raised:
            svc.confirm("BKG-10023")
        self.assertEqual((raised.exception.status, raised.exception.code), (409, "seats_gone"))
        self.assertIn("WN1046", raised.exception.message)
        fresh = svc.get_booking("BKG-10023")["suggestion"]
        self.assertNotIn("WN1046", [l["flight_no"] for l in fresh["legs"]])
        self.assertEqual([(l["flight_no"], l["passengers"]) for l in fresh["legs"]], [("WN1140", 3), ("WN1020", 1)])

    def test_no_option_cannot_be_confirmed(self):
        b = booking("NONE", 2, "2026-11-17T00:00:00Z", route=("DEN", "XXX"))
        svc = make_service(FakeSource([b], HOU))
        svc.list_bookings()
        with self.assertRaises(Exception) as raised:
            svc.confirm("NONE")
        self.assertEqual(raised.exception.status, 422)


class TimingTests(unittest.TestCase):
    def test_opened_at_is_kept_from_the_first_open_and_elapsed_is_computed_from_it(self):
        clock = Clock("2026-11-18T09:00:00Z")
        source = FakeSource([FAMILY], HOU)
        svc = make_service(source, clock=clock)
        svc.list_bookings()
        svc.get_booking("BKG-10023")
        clock.advance(60)
        svc.get_booking("BKG-10023")  # a second open does not restart the clock
        clock.advance(190)
        result = svc.confirm("BKG-10023")
        row = source.inserted[0]
        self.assertEqual(row["opened_at"], "2026-11-18T09:00:00+00:00")
        self.assertEqual(row["confirmed_at"], "2026-11-18T09:04:10+00:00")
        self.assertEqual(row["elapsed_seconds"], 250)
        self.assertEqual(result["elapsed_seconds"], 250)

    def test_confirm_without_opening_is_not_timed(self):
        source = FakeSource([FAMILY], HOU)
        svc = make_service(source)
        svc.list_bookings()
        svc.confirm("BKG-10023")
        self.assertIsNone(source.inserted[0]["opened_at"])
        self.assertIsNone(source.inserted[0]["elapsed_seconds"])


if __name__ == "__main__":
    unittest.main()
