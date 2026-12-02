const KINDS = {
  ready_to_confirm: 'ok',
  split_party_confirm: 'warn',
  no_option_found: 'bad',
}

// The status text is always shown; colour is only a second cue.
export default function StatusBadge({ status }) {
  return <span className={`badge ${KINDS[status] || ''}`}>{status}</span>
}
