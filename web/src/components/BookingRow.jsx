import BookingPanel from './BookingPanel.jsx'
import ConfirmButton from './ConfirmButton.jsx'
import StatusBadge from './StatusBadge.jsx'

export function legSummary(leg) {
  return `${leg.flight_no} ${leg.departure_datetime} (${leg.passengers} ${leg.passengers === 1 ? 'passenger' : 'passengers'})`
}

export default function BookingRow({ booking, open, detailLoading, busy, message, onToggle, onConfirm }) {
  const s = booking.suggestion
  const panelId = `panel-${booking.booking_id}`
  const onKeyDown = (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onToggle(booking.booking_id)
    }
  }

  return (
    <li className={`booking${open ? ' open' : ''}`}>
      <div className="booking-line">
        <div
          className="booking-summary"
          role="button"
          tabIndex={0}
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => onToggle(booking.booking_id)}
          onKeyDown={onKeyDown}
        >
          <span className="cell id">{booking.booking_id}</span>
          <span className="cell name">{booking.lead_passenger_name || '(no name)'}</span>
          <span className="cell party">Party of {booking.party_size}</span>
          <span className="cell route">
            {booking.origin_airport} to {booking.destination_airport}
          </span>
          <span className="cell earliest">
            <span className="label">Earliest</span> {booking.earliest_acceptable_departure}
          </span>
          <span className="cell suggestion" data-testid="suggestion">
            {s.legs.length === 0 ? 'No flight met the rules' : s.legs.map(legSummary).join(' + ')}
            {s.source === 'rules_fallback' && <span className="tag">Model unavailable, rules suggestion</span>}
          </span>
          <span className="cell status">
            <StatusBadge status={s.suggestion_status} />
          </span>
        </div>
        <ConfirmButton
          bookingId={booking.booking_id}
          disabled={s.suggestion_status === 'no_option_found'}
          busy={busy}
          onConfirm={onConfirm}
        />
      </div>
      {message && (
        <p className="row-message" role="alert">
          {message}
        </p>
      )}
      {open && <BookingPanel id={panelId} booking={booking} loading={detailLoading} />}
    </li>
  )
}
