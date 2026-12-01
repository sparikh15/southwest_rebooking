import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from suggest_rebooking import Booking, Flight, suggest, suggest_with_model, valid_options
from supabase_loader import fetch_table, parse_booking, parse_flight
from openrouter_client import pick_with_openrouter

UTC = timezone.utc


def booking(party_size=4):
    return Booking(
        booking_id="BKG-10023",
        party_size=party_size,
        origin_airport="DEN",
        destination_airport="HOU",
        earliest_acceptable_departure=datetime(2026, 11, 18, 10, 30, tzinfo=UTC),
    )


def flight(no, departure="2026-11-18T15:00:00Z", total=4, adjacent=4, status="scheduled", weather=False):
    return Flight(
        flight_no=no,
        origin_airport="DEN",
        destination_airport="HOU",
        departure_datetime=datetime.fromisoformat(departure.replace("Z", "+00:00")).astimezone(UTC),
        open_seats_total=total,
        open_seats_adjacent_max=adjacent,
        flight_status=status,
        weather_risk_flag=weather,
    )


class FakeModel:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    def __call__(self, model_booking, options):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.flights = [
            flight("WN1020", "2026-11-18T14:50:00Z", total=6, adjacent=2),
            flight("WN1046", "2026-11-19T07:20:00Z", total=3, adjacent=3),
            flight("WN1060", "2026-11-19T14:50:00Z", total=0, adjacent=0),
            flight("WN1140", "2026-11-21T14:50:00Z", total=13, adjacent=3),
        ]

    def test_bkg_rules_return_expected_split(self):
        result = suggest(booking(), self.flights)
        self.assertEqual(result["result"], "SPLIT PARTY")
        self.assertEqual(result["legs"][0]["flight_no"], "WN1046")
        self.assertEqual(result["legs"][0]["passengers"], 3)
        self.assertEqual(result["legs"][1]["flight_no"], "WN1020")
        self.assertEqual(result["legs"][1]["passengers"], 1)

    def test_valid_options_stops_at_singles(self):
        flights = [flight("WN1046", total=3, adjacent=3), flight("FOUR", total=4, adjacent=4)]
        options = valid_options(booking(), flights)
        self.assertTrue(all(option["type"] == "SINGLE FLIGHT" for option in options))
        self.assertEqual([option["legs"][0]["flight_no"] for option in options], ["FOUR"])

    def test_valid_options_rejects_cancelled_early_wrong_route_and_incomplete(self):
        cancelled = flight("CXL", status="cancelled")
        early = flight("EARLY", "2026-11-18T10:00:00Z", 4, 4)
        wrong_route = Flight("WRONG", "ATL", "HOU", datetime(2026, 11, 20, tzinfo=UTC), 4, 4, "scheduled", False)
        incomplete = Flight("INCOMPLETE", "DEN", "HOU", datetime(2026, 11, 20, tzinfo=UTC), 0, 0, "scheduled", False)
        options = valid_options(booking(), [cancelled, early, wrong_route, incomplete])
        self.assertEqual(options, [])

    def test_split_legs_are_different_flights(self):
        options = valid_options(booking(), self.flights)
        for option in options:
            if option["type"] == "SPLIT PARTY":
                self.assertEqual(len(option["legs"]), 2)
                self.assertNotEqual(option["legs"][0]["flight_no"], option["legs"][1]["flight_no"])

    def test_valid_option_id_is_accepted_as_model(self):
        options = valid_options(booking(), self.flights)
        model = FakeModel({"option_id": options[0]["id"], "reason": "Selected valid option"})
        result = suggest_with_model(booking(), self.flights, model)
        self.assertEqual(result["source"], "model")

    def test_unknown_option_bad_json_timeout_http_fallback(self):
        options = valid_options(booking(), self.flights)
        unknown_id = options[-1]["id"] + 100
        for model in (
            FakeModel({"option_id": unknown_id, "reason": "bad"}),
            FakeModel(ValueError("bad JSON")),
            FakeModel(TimeoutError("timeout")),
            FakeModel(RuntimeError("HTTP error")),
        ):
            result = suggest_with_model(booking(), self.flights, model)
            self.assertEqual(result["source"], "rules_fallback")

    def test_no_options_model_is_not_called(self):
        model = FakeModel({"option_id": 1, "reason": "bad"})
        result = suggest_with_model(booking(), [flight("CXL", status="cancelled")], model)
        self.assertEqual(result["result"], "NO SUGGESTION")
        self.assertEqual(model.calls, 0)

    def test_model_request_contains_no_passenger_name(self):
        captured = {}

        def fake_urlopen(request, timeout):
            captured["payload"] = json.loads(request.data.decode("utf-8"))

            class Response:
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self):
                    return json.dumps({"choices": [{"message": {"content": '{"option_id":1,"reason":"test"}'}}]}).encode("utf-8")

            return Response()

        options = valid_options(booking(), self.flights)
        with patch("openrouter_client.urlopen", side_effect=fake_urlopen):
            pick_with_openrouter(booking(), options, "test-key", "test-model")
        payload_text = json.dumps(captured["payload"])
        self.assertNotIn("A. Nkemelu", payload_text)
        self.assertNotIn("lead_passenger_name", payload_text)


class LoaderTests(unittest.TestCase):
    def test_timestamptz_and_real_types(self):
        parsed_booking = parse_booking({
            "booking_id": "BKG-1", "party_size": 4, "origin_airport": "DEN",
            "destination_airport": "HOU", "earliest_acceptable_departure": "2026-11-18T12:00:00+00:00",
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
