"""Text the agent records with a rebooking: the waiver documentation line and, for a split party, one
cross-reference note per flight (SPEC.md 4.4 and 6.2; docs/RULES.md R13).

Both are built from the suggestion the agent is looking at, shown in the panel for review before
Confirm, and rebuilt identically on Confirm to be stored on the confirmation row.
"""
from __future__ import annotations

from typing import Any, Optional

from suggest_rebooking import Booking

DOCUMENTATION_PREFIX = "STORM WAIVER DEN NOV26"


def confirmation_number(booking: Booking) -> str:
    """The booking's original confirmation number. The data has no separate column, so this is the
    booking id (an assumption recorded in SPEC.md, Open questions)."""
    return booking.booking_id


def documentation_line(booking: Booking) -> Optional[str]:
    """Waiver-eligible bookings only; the bulletin says non-covered bookings never get this line."""
    return f"{DOCUMENTATION_PREFIX} {confirmation_number(booking)}" if booking.waiver_eligible else None


def split_notes(booking: Booking, legs: list[dict[str, Any]]) -> list[dict[str, str]]:
    """One note per flight of a split party, so whoever picks up either flight can find the rest.

    `legs` are display legs: flight_no, departure_datetime (as stored) and passengers. The first leg
    is the group travelling together, which includes the lead passenger. The note names the booking,
    not the passenger: the booking number is how the gate finds the party, and names stay in their own
    field (the API tests check this).
    """
    if len(legs) != 2:
        return []
    header = f"PARTY SPLIT {confirmation_number(booking)}, party of {booking.party_size}."
    reason = f"Reason: no flight had {booking.party_size} seats side by side."
    original = f" Original flight {booking.cancelled_flight_no} (cancelled)." if booking.cancelled_flight_no else ""
    closing = " Customer agreed to the split; agent confirmed on the rebooking page."

    def who(leg: dict[str, Any], index: int) -> str:
        count = leg["passengers"]
        people = f"{count} passenger{'s' if count != 1 else ''}"
        return f"{people} including the lead passenger" if index == 0 else people

    notes = []
    for index, leg in enumerate(legs):
        other_index = 1 - index
        other = legs[other_index]
        notes.append({
            "flight_no": leg["flight_no"],
            "text": (f"{header} This flight {leg['flight_no']} {leg['departure_datetime']}: {who(leg, index)}. "
                     f"Rest of party: {who(other, other_index)} on {other['flight_no']} departing "
                     f"{other['departure_datetime']}. {reason}{original}{closing}"),
        })
    return notes
