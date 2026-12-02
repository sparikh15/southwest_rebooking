// Records the agent's decision on the server. It never books a flight.
export default function ConfirmButton({ bookingId, disabled, busy, onConfirm }) {
  return (
    <button
      type="button"
      className="confirm"
      disabled={disabled || busy}
      aria-label={`Confirm ${bookingId}`}
      title={disabled ? 'No flight met the rules, so there is nothing to confirm' : undefined}
      onClick={() => onConfirm(bookingId)}
    >
      {busy ? 'Confirming...' : 'Confirm'}
    </button>
  )
}
