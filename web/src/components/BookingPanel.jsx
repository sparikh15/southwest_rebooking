const REASONS = [
  ['cancelled', 'cancelled'],
  ['before_earliest', 'leave before the earliest acceptable time'],
  ['outside_waiver_window', 'leave outside the 18 to 23 Nov waiver window'],
  ['no_open_seats', 'have no open seats'],
  ['inconsistent_seat_data', 'have inconsistent seat data'],
]

function Rejections({ booking }) {
  const r = booking.suggestion.rejections || {}
  const route = `${booking.origin_airport} to ${booking.destination_airport}`
  const items = REASONS.filter(([key]) => r[key] > 0).map(([key, text]) => `${r[key]} ${text}`)
  if (r.valid_but_too_few_seats_together > 0) {
    items.push(
      `${r.valid_but_too_few_seats_together} otherwise valid, but the largest block of seats side by side is ` +
        `${r.largest_block_side_by_side} (a party of ${booking.party_size} needs ${booking.party_size} together, ` +
        `or ${booking.party_size - 1} together plus 1 seat on another flight)`,
    )
  }
  return (
    <div className="no-option">
      <p className="strong">No flight met the rules for this booking.</p>
      <p>
        {r.flights_on_route || 0} flight{r.flights_on_route === 1 ? '' : 's'} on {route}
        {items.length ? ':' : '.'}
      </p>
      {items.length > 0 && (
        <ul>
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
      <p>Ask a lead, or hand this booking off to Revenue Management.</p>
    </div>
  )
}

function Waiver({ booking }) {
  if (booking.waiver_eligible) {
    return (
      <p>
        <span className="label">Storm waiver:</span> <strong>Yes</strong>, no fare difference, no change fee.
      </p>
    )
  }
  return (
    <p>
      <span className="label">Storm waiver:</span> <strong>No</strong>, not covered by the storm waiver; original{' '}
      {booking.fare_class || 'fare class'} rules apply, a fare difference may be collected.
    </p>
  )
}

// What Confirm stores with the decision. The server builds this text and stores exactly what is shown.
function RecordedText({ suggestion }) {
  const { documentation_line: line, notes = [] } = suggestion
  return (
    <div className="recorded" aria-label="Recorded with Confirm">
      <p className="label">Review before Confirm. This is recorded with your decision:</p>
      {line ? (
        <p>
          Documentation line: <code>{line}</code>
        </p>
      ) : (
        <p>No documentation line: the booking is not covered by the storm waiver.</p>
      )}
      {notes.map((note) => (
        <p key={note.flight_no}>
          Note on {note.flight_no}: <code>{note.text}</code>
        </p>
      ))}
    </div>
  )
}

function LegBadges({ leg }) {
  return (
    <>
      {leg.status === 'delayed' && <span className="badge warn">Delayed</span>}
      {leg.weather_risk_flag && <span className="badge warn">Weather risk</span>}
      {leg.status !== 'delayed' && !leg.weather_risk_flag && <span className="badge ok">Scheduled, no weather risk</span>}
    </>
  )
}

export default function BookingPanel({ id, booking, loading }) {
  const s = booking.suggestion
  const split = s.suggestion_status === 'split_party_confirm'
  const lead = booking.lead_passenger_name || 'the lead passenger'

  return (
    <section id={id} className="panel" aria-label={`Details for ${booking.booking_id}`}>
      {loading && <p className="subtle" role="status">Finding suggestion...</p>}

      {s.suggestion_status === 'no_option_found' ? (
        <Rejections booking={booking} />
      ) : (
        <>
          {split && (
            <div className="split">
              <p className="strong">
                {s.legs[0].passengers} passengers, including {lead}, seated together on {s.legs[0].flight_no} (
                {s.legs[0].departure_datetime})
              </p>
              <p className="strong">
                1 passenger on {s.legs[1].flight_no} departing {s.legs[1].departure_datetime}
              </p>
              {s.warnings.map((w) => (
                <p key={w} className="warning" role="note">
                  Warning: {w}
                </p>
              ))}
            </div>
          )}
          <table className="legs">
            <thead>
              <tr>
                <th scope="col">Flight</th>
                <th scope="col">Departs</th>
                <th scope="col">Open seats</th>
                <th scope="col">Largest block of seats side by side</th>
                <th scope="col">Passengers assigned</th>
                <th scope="col">Flags</th>
              </tr>
            </thead>
            <tbody>
              {s.legs.map((leg) => (
                <tr key={leg.flight_no}>
                  <td>{leg.flight_no}</td>
                  <td>{leg.departure_datetime}</td>
                  <td>{leg.open_seats_total}</td>
                  <td>{leg.open_seats_adjacent_max}</td>
                  <td>{leg.passengers}</td>
                  <td>
                    <LegBadges leg={leg} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            <span className="label">Why this option:</span> {s.reason}
            {s.source === 'rules_fallback' && (
              <span className="subtle"> ({s.fallback_note || 'Model unavailable, rules suggestion'})</span>
            )}
          </p>
          <RecordedText suggestion={s} />
        </>
      )}
      <Waiver booking={booking} />
    </section>
  )
}
