import BookingRow from './BookingRow.jsx'

export default function BookingList({ bookings, openId, detailLoading, busyId, rowMessages, onToggle, onConfirm }) {
  if (bookings.length === 0) {
    return <p className="empty">No cancelled bookings are waiting.</p>
  }
  return (
    <>
      <p className="count">{bookings.length} waiting</p>
      <ul className="booking-list" aria-label="Cancelled bookings waiting for rebooking">
        {bookings.map((booking) => (
          <BookingRow
            key={booking.booking_id}
            booking={booking}
            open={openId === booking.booking_id}
            detailLoading={detailLoading === booking.booking_id}
            busy={busyId === booking.booking_id}
            message={rowMessages[booking.booking_id]}
            onToggle={onToggle}
            onConfirm={onConfirm}
          />
        ))}
      </ul>
    </>
  )
}
