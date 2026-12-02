"""Timing log for the timed itineraries: `python -m timing_report`.

Reads the confirmations table. The clock for an itinerary starts when the agent first opens it on the
page and stops at Confirm; the server stores elapsed_seconds on the confirmation row. This is the only
place the average is calculated.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

AVERAGE_LIMIT_SECONDS = 7 * 60   # flag an average of 7 minutes or more
SINGLE_LIMIT_SECONDS = 9 * 60    # flag any itinerary over 9 minutes


def mmss(seconds: float) -> str:
    seconds = int(round(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def format_report(rows: Iterable[Mapping[str, Any]]) -> str:
    rows = sorted(rows, key=lambda r: str(r.get("confirmed_at") or ""))
    lines, timed = [], []
    for row in rows:
        elapsed = row.get("elapsed_seconds")
        if elapsed is None:
            lines.append(f"{row.get('booking_id')}  not timed (confirmed without being opened)")
            continue
        timed.append((row.get("booking_id"), float(elapsed)))
        lines.append(f"{row.get('booking_id')}  {mmss(float(elapsed))}")
    if not timed:
        lines.append("No timed itineraries yet.")
        return "\n".join(lines)
    average = sum(e for _, e in timed) / len(timed)
    lines.append(f"Average  {mmss(average)} over {len(timed)} itinerar{'y' if len(timed) == 1 else 'ies'}")
    if average >= AVERAGE_LIMIT_SECONDS:
        lines.append("FLAG: the average is 7 minutes or more")
    for booking_id, elapsed in timed:
        if elapsed > SINGLE_LIMIT_SECONDS:
            lines.append(f"FLAG: {booking_id} took more than 9 minutes")
    return "\n".join(lines)


def main() -> int:
    from config import load_settings
    from supabase_loader import SupabaseSource
    try:
        rows = SupabaseSource.from_settings(load_settings()).load_confirmations()
    except Exception as exc:  # config and loader messages never contain keys or URLs
        print(f"Unable to read confirmations: {exc}")
        return 1
    print(format_report(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
