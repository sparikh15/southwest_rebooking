"""Shared test data and fakes. Offline only: nothing here talks to Supabase or OpenRouter."""
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rebooking_service import RebookingService  # noqa: E402
from suggest_rebooking import Booking, Flight  # noqa: E402
from supabase_loader import DuplicateRow  # noqa: E402

VALID_STATUSES = {"ready_to_confirm", "split_party_confirm", "no_option_found"}


def at(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def flight(no, departure, total, adjacent, status="scheduled", weather=False, route=("DEN", "HOU")):
    return Flight(no, route[0], route[1], at(departure), total, adjacent, status, weather,
                  departure_text=departure.replace("Z", "+00:00"))


def booking(booking_id, party, cancelled, earliest="2026-11-18T10:30:00Z", name="", waiver=True,
            route=("DEN", "HOU"), fare="Wanna Get Away"):
    return Booking(booking_id, party, route[0], route[1], at(earliest), lead_passenger_name=name,
                   cancellation_time=at(cancelled), waiver_eligible=waiver, fare_class=fare,
                   earliest_text=earliest.replace("Z", "+00:00"), cancellation_text=cancelled)


# Real DEN to HOU rows from the availability data (WN1006 leaves before BKG-10023's earliest time).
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
FAMILY = booking("BKG-10023", 4, "2026-11-16T08:00:00Z", name="A. Nkemelu")


class FakeSource:
    """Stands in for SupabaseSource: same four methods, data in memory."""

    def __init__(self, bookings, flights, confirmations=None):
        self.bookings, self.flights = list(bookings), list(flights)
        self.confirmations = list(confirmations or [])
        self.inserted = []

    def load(self):
        return self.bookings, self.flights

    def load_confirmations(self):
        return [dict(r) for r in self.confirmations]

    def insert_confirmation(self, row):
        if any(r["booking_id"] == row["booking_id"] for r in self.confirmations):
            raise DuplicateRow("duplicate")
        self.confirmations.append(dict(row))
        self.inserted.append(dict(row))


class Clock:
    def __init__(self, start="2026-11-18T09:00:00Z"):
        self.value = at(start)

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += timedelta(seconds=seconds)


class CountingModel:
    """Always picks option 1 and counts calls."""

    def __init__(self):
        self.calls = 0
        self._lock = threading.Lock()

    def __call__(self, b, options):
        with self._lock:
            self.calls += 1
        return {"option_id": 1, "reason": "Whole party leaves soonest."}


def make_service(source, model=None, clock=None, timeout=5.0):
    return RebookingService(lambda: source, model, timeout, now=clock or Clock())
