import { useState } from 'react'

import { REVIEW_FIELD, TEXT } from '../config.js'
import { api } from '../lib/api.js'

/** Phrases speech-to-text was unsure of, plus items the AI flagged as ambiguous. */
export function reviewItems(entry) {
  const unclear = entry.result?.[REVIEW_FIELD]
  return {
    sttUnsure: entry.meta?.low_confidence ?? [],
    aiUnclear: Array.isArray(unclear) ? unclear.filter(Boolean) : [],
  }
}

/**
 * "Please check" box shown when anything might be wrong. Medical data should never be
 * trusted silently: the user sees what is uncertain and can rerun the AI step carefully.
 */
export default function ReviewNotice({ entry, online, onRechecked }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const { sttUnsure, aiUnclear } = reviewItems(entry)
  if (!sttUnsure.length && !aiUnclear.length) return null

  const recheck = async () => {
    setBusy(true)
    setError(null)
    try {
      onRechecked(await api.recheckEntry(entry.id))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
      <p className="font-semibold">⚠ {TEXT.reviewTitle}</p>
      {sttUnsure.length > 0 && (
        <div>
          <p>{TEXT.sttUnsure}</p>
          <ul className="mt-1 list-disc pl-5">
            {sttUnsure.map((s, i) => (
              <li key={i}>“{s}”</li>
            ))}
          </ul>
        </div>
      )}
      {aiUnclear.length > 0 && (
        <div>
          <p>{TEXT.aiUnclear}</p>
          <ul className="mt-1 list-disc pl-5">
            {aiUnclear.map((s, i) => (
              <li key={i}>{String(s)}</li>
            ))}
          </ul>
        </div>
      )}
      {entry.meta?.rechecked ? (
        <p className="font-medium text-emerald-700">✓ {TEXT.rechecked}</p>
      ) : entry.meta?.processed_by === 'rules' ? null : (
        <button
          type="button"
          onClick={recheck}
          disabled={busy || !online}
          className="rounded-lg bg-amber-600 px-3 py-1.5 font-medium text-white disabled:opacity-50"
        >
          {busy ? TEXT.rechecking : TEXT.recheck}
        </button>
      )}
      {error && <p className="text-red-700">{error}</p>}
    </div>
  )
}

const seconds = (ms) => `${(ms / 1000).toFixed(1)} s`

/** Small latency line, e.g. "Speech 0.9 s · AI 1.2 s · total 2.4 s". */
export function Timings({ timings, clientMs, rules }) {
  if (!timings && !rules) return null
  timings ??= {}
  const parts = [
    rules && TEXT.rulesLabel,
    timings.stt_ms != null && `Speech ${seconds(timings.stt_ms)}`,
    timings.llm_ms != null && `AI ${seconds(timings.llm_ms)}`,
    clientMs != null ? `total ${seconds(clientMs)}` : timings.total_ms != null && `server ${seconds(timings.total_ms)}`,
  ].filter(Boolean)
  return <p className="text-xs tabular-nums text-slate-400">{parts.join(' · ')}</p>
}
