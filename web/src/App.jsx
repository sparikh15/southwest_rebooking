import { useCallback, useEffect, useState } from 'react'
import { confirmBooking, getBooking, getBookings } from './api.js'
import BookingList from './components/BookingList.jsx'

export const CONFIRM_NOTE = "Confirm records your decision; the booking is made in Southwest's systems."

export default function App() {
  const [bookings, setBookings] = useState([])
  const [state, setState] = useState('loading') // loading | ready | error
  const [loadError, setLoadError] = useState('')
  const [openId, setOpenId] = useState(null)
  const [detailLoading, setDetailLoading] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const [rowMessages, setRowMessages] = useState({})
  const [notice, setNotice] = useState('')

  // Loaded once on open and again only when the agent presses Refresh or Retry. No polling.
  const load = useCallback(async () => {
    setState('loading')
    setLoadError('')
    try {
      setBookings(await getBookings())
      setRowMessages({})
      setState('ready')
    } catch (err) {
      setLoadError(err.message)
      setState('error')
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const removeRow = (id) => {
    setBookings((rows) => rows.filter((r) => r.booking_id !== id))
    setOpenId((current) => (current === id ? null : current))
  }

  const setRowMessage = (id, message) => setRowMessages((m) => ({ ...m, [id]: message }))

  // Re-read one row from the server (records the open time; computes its suggestion if needed).
  const refreshRow = async (id, keepMessage) => {
    setDetailLoading(id)
    try {
      const row = await getBooking(id)
      setBookings((rows) => rows.map((r) => (r.booking_id === id ? row : r)))
      if (!keepMessage) setRowMessage(id, '')
    } catch (err) {
      if (err.code === 'already_confirmed' || err.status === 404) {
        removeRow(id)
        setNotice(`${id}: ${err.message}`)
      } else {
        setRowMessage(id, err.message)
      }
    } finally {
      setDetailLoading((current) => (current === id ? null : current))
    }
  }

  const toggle = (id) => {
    if (openId === id) {
      setOpenId(null)
      return
    }
    setOpenId(id)
    refreshRow(id)
  }

  const confirm = async (id) => {
    setBusyId(id)
    setRowMessage(id, '')
    try {
      await confirmBooking(id)
      removeRow(id)
      setNotice(`Recorded your confirmation for ${id}.`)
    } catch (err) {
      setRowMessage(id, err.message)
      if (err.status === 409) {
        setOpenId(id)
        await refreshRow(id, true)
      }
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="app">
      <header className="app-header">
        <div>
          <h1>Storm rebooking queue</h1>
          <p className="subtle">
            Cancelled bookings still waiting, newest cancellation first. Times are shown exactly as
            stored.
          </p>
        </div>
        <div className="header-actions">
          <p className="confirm-note">{CONFIRM_NOTE}</p>
          <button type="button" className="secondary" onClick={load} disabled={state === 'loading'}>
            Refresh
          </button>
        </div>
      </header>

      {notice && (
        <p className="notice" role="status">
          {notice}{' '}
          <button type="button" className="link" onClick={() => setNotice('')}>
            Dismiss
          </button>
        </p>
      )}

      {state === 'loading' && (
        <p className="loading" role="status">
          Finding suggestions...
        </p>
      )}

      {state === 'error' && (
        <div className="error" role="alert">
          <p>Could not load the waiting list. {loadError}</p>
          <button type="button" onClick={load}>
            Retry
          </button>
        </div>
      )}

      {state === 'ready' && (
        <BookingList
          bookings={bookings}
          openId={openId}
          detailLoading={detailLoading}
          busyId={busyId}
          rowMessages={rowMessages}
          onToggle={toggle}
          onConfirm={confirm}
        />
      )}
    </div>
  )
}
