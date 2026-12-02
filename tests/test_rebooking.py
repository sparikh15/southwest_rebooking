import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openrouter_client import pick_with_openrouter, strip_code_fences  # noqa: E402
from suggest_rebooking import (Booking, Flight, SPLIT_WARNING, main, suggest,  # noqa: E402
                               valid_options)

UTC = timezone.utc


def booking(party_size=4):
    return Booking("BKG-10023", party_size, "DEN", "HOU", datetime(2026, 11, 18, 10, 30, tzinfo=UTC))


def flight(no, departure="2026-11-18T15:00:00Z", total=4, adjacent=4, status="scheduled", weather=False):
    when = datetime.fromisoformat(departure.replace("Z", "+00:00")).astimezone(UTC)
    return Flight(no, "DEN", "HOU", when, total, adjacent, status, weather)


class FakeModel:
    def __init__(self, result):
        self.result, self.calls = result, 0

    def __call__(self, model_booking, options):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps({"choices": [{"message": {"content": self.content}}]}).encode("utf-8")


# Real DEN to HOU rows from the availability data (WN1006 leaves before the earliest time).
HOU = [
    flight("WN1006", "2026-11-18T07:20:00Z", 4, 2),
    flight("WN1020", "2026-11-18T14:50:00Z", 6, 2),
    flight("WN1046", "2026-11-19T07:20:00Z", 3, 3),
    flight("WN1060", "2026-11-19T14:50:00Z", 0, 0),
    flight("WN1086", "2026-11-20T07:20:00Z", 9, 2),
    flight("WN1100", "2026-11-20T14:50:00Z", 1, 1),
    flight("WN1126", "2026-11-21T07:20:00Z", 7, 2),
    flight("WN1140", "2026-11-21T14:50:00Z", 13, 3),
]


class RulesTests(unittest.TestCase):
    def test_bkg_10023_is_three_on_wn1046_and_one_on_wn1020(self):
        result = suggest(booking(), HOU)
        self.assertEqual(result["result"], "SPLIT PARTY")
        self.assertEqual([(l["flight_no"], l["passengers"]) for l in result["legs"]],
                         [("WN1046", 3), ("WN1020", 1)])
        self.assertEqual(result["warnings"], [SPLIT_WARNING])
        self.assertTrue(result["agent_confirmation_required"])

    def test_total_seats_is_not_seats_together(self):
        self.assertNotEqual(suggest(booking(), [flight("WN1020", total=6, adjacent=2)])["result"], "SINGLE FLIGHT")

    def test_single_flight_stops_with_no_split_and_no_warning(self):
        result = suggest(booking(), HOU + [flight("FOUR", "2026-11-22T09:00:00Z", 8, 4)])
        self.assertEqual(result["result"], "SINGLE FLIGHT")
        self.assertEqual(len(result["legs"]), 1)
        self.assertEqual(result["warnings"], [])

    def test_a_later_flight_with_four_together_beats_any_split(self):
        options = valid_options(booking(), HOU + [flight("LATE4", "2026-11-23T09:00:00Z", 5, 4)])
        self.assertTrue(all(o["type"] == "SINGLE FLIGHT" for o in options))

    def test_excluded_flights(self):
        wrong_route = Flight("WRONG", "ATL", "HOU", datetime(2026, 11, 20, tzinfo=UTC), 4, 4, "scheduled", False)
        flights = [flight("CXL", status="cancelled"), flight("EARLY", "2026-11-18T10:00:00Z"),
                   wrong_route, flight("ZERO", total=0, adjacent=0), flight("BAD", total=2, adjacent=5)]
        self.assertEqual(valid_options(booking(), flights), [])

    def test_waiver_window_applies_only_to_waiver_eligible_bookings(self):
        flights = [flight("LAST", "2026-11-23T23:30:00Z"), flight("AFTER", "2026-11-24T00:30:00Z")]
        covered = Booking("W", 4, "DEN", "HOU", datetime(2026, 11, 18, 10, 30, tzinfo=UTC), waiver_eligible=True)
        not_covered = Booking("N", 4, "DEN", "HOU", datetime(2026, 11, 18, 10, 30, tzinfo=UTC), waiver_eligible=False)
        self.assertEqual([o["legs"][0]["flight_no"] for o in valid_options(covered, flights)], ["LAST"])
        self.assertEqual([o["legs"][0]["flight_no"] for o in valid_options(not_covered, flights)], ["LAST", "AFTER"])

    def test_split_legs_are_different_flights(self):
        for option in valid_options(booking(), HOU):
            self.assertNotEqual(option["legs"][0]["flight_no"], option["legs"][1]["flight_no"])

    def test_options_are_ordered_soonest_first_and_ids_are_sequential(self):
        options = valid_options(booking(), HOU)
        self.assertEqual([o["id"] for o in options], list(range(1, len(options) + 1)))
        self.assertEqual([l["flight_no"] for l in options[0]["legs"]], ["WN1046", "WN1020"])

    def test_party_of_one_is_never_split(self):
        self.assertEqual(suggest(booking(1), [flight("EMPTYISH", total=0, adjacent=0)])["result"], "NO SUGGESTION")

    def test_delayed_is_allowed_and_visible_on_the_leg(self):
        result = suggest(booking(1), [flight("D", status="delayed", weather=True, total=2, adjacent=2)])
        self.assertEqual(result["legs"][0]["status"], "delayed")
        self.assertTrue(result["legs"][0]["weather_risk_flag"])


class ModelStepTests(unittest.TestCase):
    def test_valid_option_id_is_accepted(self):
        result = suggest(booking(), HOU, FakeModel({"option_id": 2, "reason": "later but safer"}))
        self.assertEqual(result["source"], "model")
        self.assertEqual(result["legs"], valid_options(booking(), HOU)[1]["legs"])
        self.assertEqual(result["warnings"], [SPLIT_WARNING])

    def test_every_failure_falls_back_to_the_rules(self):
        options = valid_options(booking(), HOU)
        for reply in ({"option_id": 999, "reason": "x"}, {"option_id": True, "reason": "x"},
                      {"option_id": 1.0, "reason": "x"}, {"reason": "no id"}, ["not", "a", "dict"],
                      ValueError("bad JSON"), TimeoutError("timeout"), RuntimeError("HTTP error")):
            result = suggest(booking(), HOU, FakeModel(reply))
            self.assertEqual(result["source"], "rules_fallback", reply)
            self.assertEqual(result["legs"], options[0]["legs"])
            self.assertIn("fallback_note", result)

    def test_no_options_means_the_model_is_never_called(self):
        model = FakeModel({"option_id": 1, "reason": "x"})
        result = suggest(booking(), [flight("CXL", status="cancelled")], model)
        self.assertEqual(result["result"], "NO SUGGESTION")
        self.assertEqual(model.calls, 0)

    def test_unconfigured_model_uses_rules_and_says_so(self):
        result = suggest(booking(), HOU, None)
        self.assertEqual(result["source"], "rules_fallback")
        self.assertIn("not configured", result["fallback_note"])


class ClientTests(unittest.TestCase):
    def test_request_carries_only_booking_facts_and_option_facts(self):
        captured = {}

        def fake_urlopen(request, timeout):
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse('{"option_id":1,"reason":"test"}')

        with patch("openrouter_client.urlopen", side_effect=fake_urlopen):
            pick_with_openrouter(booking(), valid_options(booking(), HOU), "test-key", "test-model")
        sent = json.loads(captured["payload"]["messages"][1]["content"])
        self.assertEqual(set(sent), {"booking", "options"})
        self.assertEqual(set(sent["booking"]), {"booking_id", "party_size", "origin", "destination",
                                                "earliest_acceptable_departure"})
        for option in sent["options"]:
            self.assertEqual(set(option), {"id", "type", "legs"})
            for leg in option["legs"]:
                self.assertEqual(set(leg), {"flight_no", "passengers", "departure", "open_seats_total",
                                            "open_seats_adjacent_max", "status", "weather_risk_flag"})

    def test_fenced_reply_is_parsed(self):
        with patch("openrouter_client.urlopen", return_value=FakeResponse('```json\n{"option_id":2,"reason":"ok"}\n```')):
            self.assertEqual(pick_with_openrouter(booking(), [], "k", "m")["option_id"], 2)

    def test_failures_raise_runtime_error(self):
        with patch("openrouter_client.urlopen", side_effect=URLError("down")):
            with self.assertRaises(RuntimeError):
                pick_with_openrouter(booking(), [], "k", "m")
        with patch("openrouter_client.urlopen", return_value=FakeResponse("not json")):
            with self.assertRaises(RuntimeError):
                pick_with_openrouter(booking(), [], "k", "m")

    def test_payload_never_contains_the_passenger_name_or_new_fields(self):
        captured = {}

        def fake_urlopen(request, timeout):
            captured["body"] = request.data.decode("utf-8")
            return FakeResponse('{"option_id":1,"reason":"test"}')

        named = Booking("BKG-10023", 4, "DEN", "HOU", datetime(2026, 11, 18, 10, 30, tzinfo=UTC),
                        lead_passenger_name="Adaeze Nkemelu", cancellation_time=datetime(2026, 11, 17, tzinfo=UTC),
                        waiver_eligible=True, fare_class="Wanna Get Away Plus")
        with patch("openrouter_client.urlopen", side_effect=fake_urlopen):
            pick_with_openrouter(named, valid_options(named, HOU), "test-key", "test-model")
        self.assertNotIn("Nkemelu", captured["body"])
        self.assertNotIn("Adaeze", captured["body"])
        for field in ("lead_passenger_name", "cancellation_time", "waiver_eligible", "fare_class", "Wanna Get"):
            self.assertNotIn(field, captured["body"])

    def test_failure_reason_is_specific_and_has_no_key(self):
        import io
        from urllib.error import HTTPError

        def unauthorized(request, timeout):
            raise HTTPError(request.full_url, 401, "Unauthorized", {},
                            io.BytesIO(b'{"error":{"message":"User not found.","code":401}}'))

        with patch("openrouter_client.urlopen", side_effect=unauthorized):
            result = suggest(booking(), HOU, lambda b, o: pick_with_openrouter(b, o, "secret-test-key", "m"))
        self.assertEqual(result["source"], "rules_fallback")
        self.assertIn("HTTP 401 User not found.", result["fallback_note"])
        self.assertNotIn("secret-test-key", json.dumps(result))
        self.assertNotIn("openrouter.ai", json.dumps(result))

    def test_strip_code_fences(self):
        self.assertEqual(strip_code_fences('```json\n{"a":1}\n```'), '{"a":1}')
        self.assertEqual(strip_code_fences('{"a":1}'), '{"a":1}')


class CliTests(unittest.TestCase):
    def test_booking_id_is_required(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit) as raised:
            main([])
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
