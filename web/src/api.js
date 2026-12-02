// All data comes from the local Python server. No keys, no Supabase or OpenRouter calls here.

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message)
    this.status = status
    this.code = code
  }
}

async function call(path, options) {
  let response
  try {
    response = await fetch(path, options)
  } catch {
    throw new ApiError('Could not reach the rebooking server. Is it running?', 0, 'network')
  }
  let body = null
  try {
    body = await response.json()
  } catch {
    body = null
  }
  if (!response.ok) {
    throw new ApiError(
      (body && body.error) || `The server answered ${response.status}.`,
      response.status,
      body && body.code,
    )
  }
  return body
}

export const getBookings = () => call('/api/bookings').then((b) => b.bookings)
export const getBooking = (id) => call(`/api/bookings/${encodeURIComponent(id)}`).then((b) => b.booking)
export const confirmBooking = (id) =>
  call(`/api/bookings/${encodeURIComponent(id)}/confirm`, { method: 'POST' })
