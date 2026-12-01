import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from suggest_rebooking import (
    Booking, Flight, parse_booking, parse_flight, suggest,
    suggest_with_model, flight_is_valid,
)
from supabase_loader import SupabaseClient, load_supabase
from openrouter_client import OpenRouterClient

UTC = timezone.utc


def booking(party_size=4):
    return Booking(
        booking_id="BKG-10023", party_size=party_size,
        origin_airport="DEN", destination_airport="HOU",
        earliest_acceptable_departure=datetime(2026, 11, 18, 12, 0, tzinfo=UTC),
        lead_passenger_name="A. Nkemelu",
    )


def flight(no, departure="2026-11-18T15:00:00Z", total=4, adjacent=4, status="scheduled"):
    return Flight(no, "DEN", "HOU", datetime.fromisoformat(departure.replace("Z", "+00:00")),
                  total, adjacent, status)


class FakeModel:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    def pick(self, booking, candidates, oracle_type):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.flights = [
            flight("WN1046", total=3, adjacent=3),
            flight("WN1020", total=4, adjacent=1),
            flight("WN1140", "2026-11-19T15:00:00Z", total=3, adjacent=3),
        ]

    def test_bkg_split_model_accepted(self):
        model = FakeModel({"result": "SPLIT PARTY", "legs": [
            {"flight_no": "WN1046", "passengers": 3},
            {"flight_no": "WN1020", "passengers": 1}], "reason": "Valid split"})
        result = suggest_with_model(booking(), self.flights, model)
        self.assertEqual(result["source"], "model")
        self.assertEqual(result["legs"][0]["flight_no"], "WN1046")

    def test_later_valid_split_accepted(self):
        model = FakeModel({"result": "SPLIT PARTY", "legs": [
            {"flight_no": "WN1140", "passengers": 3},
            {"flight_no": "WN1020", "passengers": 1}], "reason": "Valid later split"})
        result = suggest_with_model(booking(), self.flights, model)
        self.assertEqual(result["source"], "model")

    def test_hallucinated_flight_fallback(self):
        model = FakeModel({"result": "SPLIT PARTY", "legs": [
            {"flight_no": "FAKE", "passengers": 3},
            {"flight_no": "WN1020", "passengers": 1}], "reason": "bad"})
        self.assertEqual(suggest_with_model(booking(), self.flights, model)["source"], "rules_fallback")

    def test_cancelled_earliest_and_same_flight_rejected(self):
        cancelled = flight("CXL", status="cancelled")
        early = flight("EARLY", "2026-11-18T10:00:00Z", 4, 4)
        model = FakeModel({"result": "SPLIT PARTY", "legs": [
            {"flight_no": "CXL", "passengers": 3}, {"flight_no": "WN1020", "passengers": 1}], "reason": "bad"})
        result = suggest_with_model(booking(), [cancelled, early] + self.flights, model)
        self.assertEqual(result["source"], "rules_fallback")
        model.result = {"result": "SPLIT PARTY", "legs": [
            {"flight_no": "WN1046", "passengers": 3}, {"flight_no": "WN1046", "passengers": 1}], "reason": "bad"}
        self.assertEqual(suggest_with_model(booking(), self.flights, model)["source"], "rules_fallback")

    def test_overfilled_wrong_total_and_split_when_single_fits(self):
        four_together = flight("FOUR", total=4, adjacent=4)
        bads = [
            {"result": "SINGLE FLIGHT", "legs": [{"flight_no": "WN1020", "passengers": 4}], "reason": "bad"},
            {"result": "SPLIT PARTY", "legs": [{"flight_no": "WN1046", "passengers": 2}, {"flight_no": "WN1020", "passengers": 2}], "reason": "bad"},
        ]
        for pick in bads:
            result = suggest_with_model(booking(), self.flights, FakeModel(pick))
            self.assertEqual(result["source"], "rules_fallback")
        oracle = suggest(booking(3), [four_together])
        self.assertEqual(oracle["result"], "SINGLE FLIGHT")
        split = {"result": "SPLIT PARTY", "legs": [{"flight_no": "FOUR", "passengers": 2}, {"flight_no": "FOUR", "passengers": 1}], "reason": "bad"}
        self.assertEqual(suggest_with_model(booking(3), [four_together], FakeModel(split))["source"], "rules_fallback")

    def test_timeout_http_error_and_non_json_are_fallback(self):
        for error in (TimeoutError("timeout"), RuntimeError("HTTP 500"), ValueError("non JSON")):
            result = suggest_with_model(booking(), self.flights, FakeModel(error))
            self.assertEqual(result["source"], "rules_fallback")

    def test_no_suggestion_never_calls_model(self):
        no_flight = [flight("CANCEL", status="cancelled")]
        model = FakeModel({"result": "SINGLE FLIGHT", "legs": [], "reason": "bad"})
        result = suggest_with_model(booking(), no_flight, model)
        self.assertEqual(result["result"], "NO SUGGESTION")
        self.assertEqual(model.calls, 0)

    def test_openrouter_request_uses_build_prompt_without_pii(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False) as prompt:
            prompt.write("FULL BUILD CONTEXT\nDo not invent flights.")
            prompt_path = prompt.name

        captured = {}

        def fake_urlopen(request, timeout):
            captured["payload"] = json.loads(request.data.decode("utf-8"))

            class Response:
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self):
                    return json.dumps({
                        "choices": [{"message": {"content": '{"result":"SPLIT PARTY","legs":[],"reason":"test"}'}}]
                    }).encode("utf-8")

            return Response()

        client = OpenRouterClient("test-key", "test-model", prompt_path=prompt_path)
        with patch("openrouter_client.urlopen", side_effect=fake_urlopen):
            client.pick(booking(), [flight("WN1046", total=3, adjacent=3)], "SPLIT PARTY")

        payload_text = json.dumps(captured["payload"])
        self.assertIn("FULL BUILD CONTEXT", payload_text)
        self.assertNotIn("A. Nkemelu", payload_text)


class ParserAndSupabaseTests(unittest.TestCase):
    def test_timestamptz_and_real_types(self):
        parsed = parse_booking({
            "booking_id": "BKG-1", "party_size": 4, "origin_airport": "DEN",
            "destination_airport": "HOU", "earliest_acceptable_departure": "2026-11-18T12:00:00+00:00",
            "waiver_eligible": True,
        })
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.earliest_acceptable_departure.tzinfo, timezone.utc)
        parsed_flight = parse_flight({
            "flight_no": "WN1", "origin_airport": "DEN", "destination_airport": "HOU",
            "departure_datetime": "2026-11-19T01:30:00+00:00", "open_seats_total": "4",
            "open_seats_adjacent_max": "3", "flight_status": "scheduled", "weather_risk_flag": False,
        })
        self.assertIsNotNone(parsed_flight)
        self.assertEqual(parsed_flight.open_seats_total, 4)

    def test_supabase_pagination(self):
        client = SupabaseClient("https://example.supabase.co", "key")
        pages = [[{"flight_no": f"WN{i}"} for i in range(1000)], [{"flight_no": "WN1000"}]]
        calls = []
        def fetch_page(request, timeout):
            page = pages.pop(0)
            class Response:
                def __enter__(self): return self
                def __exit__(self, *args): return False
                def read(self): return json.dumps(page).encode()
            return Response()
        with patch("supabase_loader.urlopen", side_effect=fetch_page):
            rows = client.fetch_table("open_booking")
        self.assertEqual(len(rows), 1001)

    def test_incomplete_row_skipped(self):
        self.assertIsNone(parse_booking({"booking_id": "X", "party_size": None}))
        self.assertIsNone(parse_flight({"flight_no": "WN1", "open_seats_total": None}))


if __name__ == "__main__":
    unittest.main()
