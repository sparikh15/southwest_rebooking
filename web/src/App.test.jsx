import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import App from './App.jsx'

const leg = (flight_no, departure_datetime, passengers, total, adjacent, extra = {}) => ({
  flight_no,
  departure_datetime,
  passengers,
  open_seats_total: total,
  open_seats_adjacent_max: adjacent,
  status: 'scheduled',
  weather_risk_flag: false,
  ...extra,
})

const FAMILY = {
  booking_id: 'BKG-10023',
  lead_passenger_name: 'A. Nkemelu',
  party_size: 4,
  origin_airport: 'DEN',
  destination_airport: 'HOU',
  earliest_acceptable_departure: '2026-11-18T10:30:00+00:00',
  cancellation_time: '2026-11-16T08:00:00+00:00',
  waiver_eligible: true,
  fare_class: 'Wanna Get Away',
  suggestion: {
    suggestion_status: 'split_party_confirm',
    source: 'model',
    reason: 'Three travel together on the earliest flight with three seats side by side.',
    fallback_note: null,
    warnings: ['Split party: the customer must agree. Confirm that no child travels without an adult before offering this; the service does not know who is a child.'],
    rejections: null,
    legs: [
      leg('WN1046', '2026-11-19T07:20:00+00:00', 3, 3, 3),
      leg('WN1020', '2026-11-18T14:50:00+00:00', 1, 6, 2, { status: 'delayed', weather_risk_flag: true }),
    ],
    documentation_line: 'STORM WAIVER DEN NOV26 BKG-10023',
    notes: [
      { flight_no: 'WN1046', text: 'PARTY SPLIT BKG-10023, party of 4. This flight WN1046: 3 passengers. Rest of party: 1 passenger on WN1020.' },
      { flight_no: 'WN1020', text: 'PARTY SPLIT BKG-10023, party of 4. This flight WN1020: 1 passenger. Rest of party: 3 passengers on WN1046.' },
    ],
  },
}

const SOLO = {
  booking_id: 'BKG-20001',
  lead_passenger_name: 'Pat Solo',
  party_size: 1,
  origin_airport: 'DEN',
  destination_airport: 'LAS',
  earliest_acceptable_departure: '2026-11-18T12:00:00+00:00',
  cancellation_time: '2026-11-15T08:00:00+00:00',
  waiver_eligible: false,
  fare_class: 'Anytime',
  suggestion: {
    suggestion_status: 'ready_to_confirm',
    source: 'rules_fallback',
    reason: 'A single flight has adjacent seats for the whole party.',
    fallback_note: 'Model unavailable, rules suggestion',
    warnings: [],
    rejections: null,
    legs: [leg('WN2001', '2026-11-18T15:00:00+00:00', 1, 5, 2)],
    documentation_line: null,
    notes: [],
  },
}

const NONE = {
  booking_id: 'BKG-30001',
  lead_passenger_name: 'R. None',
  party_size: 5,
  origin_airport: 'DEN',
  destination_airport: 'OAK',
  earliest_acceptable_departure: '2026-11-19T08:00:00+00:00',
  cancellation_time: '2026-11-14T08:00:00+00:00',
  waiver_eligible: true,
  fare_class: 'Business Select',
  suggestion: {
    suggestion_status: 'no_option_found',
    source: 'rules',
    reason: 'No valid single-flight or split-party option is available.',
    fallback_note: null,
    warnings: [],
    rejections: {
      flights_on_route: 4, cancelled: 2, before_earliest: 1, outside_waiver_window: 0, no_open_seats: 0,
      inconsistent_seat_data: 0, valid_but_too_few_seats_together: 1, largest_block_side_by_side: 2,
    },
    legs: [],
  },
}

const json = (status, body) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) })

let listResponses
let fetchMock

function setup(...responses) {
  listResponses = responses
  fetchMock = vi.fn((url, options = {}) => {
    if (url === '/api/bookings') return listResponses.length > 1 ? listResponses.shift() : listResponses[0]
    const id = decodeURIComponent(url.split('/')[3])
    if (options.method === 'POST') return json(200, { confirmed: true, booking_id: id })
    const row = [FAMILY, SOLO, NONE].find((r) => r.booking_id === id)
    return json(200, { booking: row })
  })
  vi.stubGlobal('fetch', fetchMock)
  render(<App />)
}

const calledUrl = (u) => fetchMock.mock.calls.some(([url, o]) => url === u && !(o && o.method))
const listCalls = () => fetchMock.mock.calls.filter(([url]) => url === '/api/bookings').length
const rowFor = (id) => screen.getByText(id).closest('li')

beforeEach(() => vi.restoreAllMocks())
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('agent rebooking page', () => {
  it('shows every required field and exactly one suggestion per row', async () => {
    setup(json(200, { bookings: [FAMILY, SOLO, NONE] }))
    await screen.findByText('BKG-10023')
    expect(screen.getAllByRole('listitem')).toHaveLength(3)

    const row = within(rowFor('BKG-10023'))
    for (const text of ['A. Nkemelu', 'Party of 4', 'DEN to HOU', '2026-11-18T10:30:00+00:00', 'split_party_confirm']) {
      expect(row.getByText(text, { exact: false })).toBeTruthy()
    }
    expect(row.getAllByTestId('suggestion')).toHaveLength(1)
    expect(row.getByTestId('suggestion').textContent).toContain('WN1046 2026-11-19T07:20:00+00:00 (3 passengers)')
    expect(row.getByTestId('suggestion').textContent).toContain('WN1020 2026-11-18T14:50:00+00:00 (1 passenger)')
    expect(row.getByRole('button', { name: 'Confirm BKG-10023' })).toBeTruthy()

    const solo = within(rowFor('BKG-20001'))
    expect(solo.getAllByTestId('suggestion')).toHaveLength(1)
    expect(solo.getByText('ready_to_confirm')).toBeTruthy()
    expect(solo.getByText('Model unavailable, rules suggestion')).toBeTruthy()
    expect(screen.getByText("Confirm records your decision; the booking is made in Southwest's systems.")).toBeTruthy()
  })

  it('opening a split row shows both flights, their times and the 3 + 1 text', async () => {
    setup(json(200, { bookings: [FAMILY] }))
    const summary = (await screen.findByText('BKG-10023')).closest('[role="button"]')
    expect(summary.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(summary)
    expect(summary.getAttribute('aria-expanded')).toBe('true')

    const panel = await screen.findByRole('region', { name: 'Details for BKG-10023' })
    const p = within(panel)
    expect(p.getByText('3 passengers, including A. Nkemelu, seated together on WN1046 (2026-11-19T07:20:00+00:00)')).toBeTruthy()
    expect(p.getByText('1 passenger on WN1020 departing 2026-11-18T14:50:00+00:00')).toBeTruthy()
    expect(p.getByText(/no child travels without an adult/)).toBeTruthy()
    expect(p.getByText('Largest block of seats side by side')).toBeTruthy()
    const rows = p.getAllByRole('row')
    expect(rows[1].textContent).toContain('WN1046')
    expect(rows[1].textContent).toContain('2026-11-19T07:20:00+00:00')
    expect(rows[2].textContent).toContain('WN1020')
    expect(rows[2].textContent).toContain('Delayed')
    expect(rows[2].textContent).toContain('Weather risk')
    expect(p.getByText(/no fare difference, no change fee/)).toBeTruthy()
    expect(p.getByText(FAMILY.suggestion.reason, { exact: false })).toBeTruthy()
    const recorded = within(p.getByLabelText('Recorded with Confirm'))
    expect(recorded.getByText('STORM WAIVER DEN NOV26 BKG-10023')).toBeTruthy()
    expect(recorded.getByText(FAMILY.suggestion.notes[0].text)).toBeTruthy()
    expect(recorded.getByText(FAMILY.suggestion.notes[1].text)).toBeTruthy()
    await waitFor(() => expect(calledUrl('/api/bookings/BKG-10023')).toBe(true))
  })

  it('no_option_found opens with the plain message and Confirm disabled', async () => {
    setup(json(200, { bookings: [NONE] }))
    fireEvent.click((await screen.findByText('BKG-30001')).closest('[role="button"]'))
    const panel = await screen.findByRole('region', { name: 'Details for BKG-30001' })
    expect(within(panel).getByText('No flight met the rules for this booking.')).toBeTruthy()
    expect(within(panel).getByText('2 cancelled')).toBeTruthy()
    expect(within(panel).getByText(/Revenue Management/)).toBeTruthy()
    expect(within(panel).getByText(/not covered|no fare difference/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Confirm BKG-30001' }).disabled).toBe(true)
  })

  it('shows the not-covered fare text for waiver_eligible = false', async () => {
    setup(json(200, { bookings: [SOLO] }))
    fireEvent.click((await screen.findByText('BKG-20001')).closest('[role="button"]'))
    const panel = await screen.findByRole('region', { name: 'Details for BKG-20001' })
    expect(within(panel).getByText(/not covered by the storm waiver; original Anytime rules apply/)).toBeTruthy()
    expect(within(panel).getByText(/No documentation line/)).toBeTruthy()
  })

  it('Confirm removes the row without reloading the list', async () => {
    setup(json(200, { bookings: [FAMILY, SOLO] }))
    await screen.findByText('BKG-10023')
    fireEvent.click(screen.getByRole('button', { name: 'Confirm BKG-10023' }))
    await waitFor(() => expect(screen.queryByText('BKG-10023')).toBeNull())
    expect(screen.getByText('BKG-20001')).toBeTruthy()
    expect(fetchMock).toHaveBeenCalledWith('/api/bookings/BKG-10023/confirm', { method: 'POST' })
    expect(listCalls()).toBe(1)
  })

  it('disables Confirm while the request runs', async () => {
    setup(json(200, { bookings: [FAMILY] }))
    await screen.findByText('BKG-10023')
    let finish
    fetchMock.mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)))
    const button = screen.getByRole('button', { name: 'Confirm BKG-10023' })
    fireEvent.click(button)
    await waitFor(() => expect(button.disabled).toBe(true))
    finish({ ok: true, status: 200, json: () => Promise.resolve({ confirmed: true }) })
    await waitFor(() => expect(screen.queryByText('BKG-10023')).toBeNull())
  })

  it('a 409 shows the message and refreshes that row', async () => {
    setup(json(200, { bookings: [FAMILY] }))
    await screen.findByText('BKG-10023')
    fetchMock.mockImplementationOnce(() =>
      json(409, { error: 'The seats on WN1046 and WN1020 are no longer available.', code: 'seats_gone' }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Confirm BKG-10023' }))
    expect(await screen.findByText(/no longer available/)).toBeTruthy()
    await waitFor(() => expect(calledUrl('/api/bookings/BKG-10023')).toBe(true))
    expect(screen.getByText('BKG-10023')).toBeTruthy()
  })

  it('a failed load shows the error and Retry, and Retry reloads', async () => {
    setup(json(502, { error: 'Supabase query failed for table open_booking: HTTP 401 Unauthorized' }),
      json(200, { bookings: [SOLO] }))
    expect(await screen.findByText(/Could not load the waiting list/)).toBeTruthy()
    expect(screen.getByText(/HTTP 401/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('BKG-20001')).toBeTruthy()
    expect(listCalls()).toBe(2)
  })

  it('Refresh reloads the list', async () => {
    setup(json(200, { bookings: [FAMILY] }), json(200, { bookings: [FAMILY, SOLO] }))
    await screen.findByText('BKG-10023')
    expect(screen.queryByText('BKG-20001')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
    expect(await screen.findByText('BKG-20001')).toBeTruthy()
    expect(listCalls()).toBe(2)
  })

  it('loads once and does not poll', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    setup(json(200, { bookings: [FAMILY] }))
    await screen.findByText('BKG-10023')
    vi.advanceTimersByTime(10 * 60 * 1000)
    expect(listCalls()).toBe(1)
    vi.useRealTimers()
  })
})
