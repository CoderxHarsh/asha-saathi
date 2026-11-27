import { useState } from 'react'

import { TEXT } from '../config.js'
import { api } from '../lib/api.js'
import { formatDate } from '../lib/format.js'
import ResultView from './ResultView.jsx'
import ReviewNotice, { Timings } from './ReviewNotice.jsx'

/** One saved entry: editable transcript (re-processes on save), result, delete. */
export default function EntryDetail({ entry, online, onBack, onChange, onDelete }) {
  const [transcript, setTranscript] = useState(entry.transcript)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [confirmDelete, setConfirmDelete] = useState(false)

  const run = async (action) => {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const save = () => run(async () => onChange(await api.updateEntry(entry.id, transcript.trim())))
  const remove = () => run(async () => {
    await api.deleteEntry(entry.id)
    onDelete(entry.id)
  })

  const edited = transcript.trim() && transcript.trim() !== entry.transcript

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <button type="button" onClick={onBack} className="text-sm font-medium text-brand hover:underline">
          ← Back
        </button>
        <span className="text-sm text-slate-500">{formatDate(entry.recorded_at || entry.created_at)}</span>
      </div>

      <ReviewNotice entry={entry} online={online} onRechecked={onChange} />

      <section className="space-y-3 rounded-2xl bg-white p-5 shadow-sm ring-1 ring-slate-200">
        <h2 className="text-sm font-semibold text-slate-500">{TEXT.result}</h2>
        <ResultView result={entry.result} />
        <Timings timings={entry.meta?.timings} rules={entry.meta?.processed_by === 'rules'} />
      </section>

      <section className="space-y-2">
        <label htmlFor="transcript" className="text-sm font-semibold text-slate-500">
          {TEXT.transcript}
        </label>
        <textarea
          id="transcript"
          rows={4}
          value={transcript}
          onChange={(e) => setTranscript(e.target.value)}
          className="w-full rounded-xl border border-slate-300 bg-white p-3 focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand-soft"
        />
        {edited && (
          <button
            type="button"
            onClick={save}
            disabled={busy || !online}
            className="w-full rounded-xl bg-brand py-3 font-semibold text-white disabled:opacity-50"
          >
            {busy ? TEXT.processing : 'Save and re-process'}
          </button>
        )}
      </section>

      {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}

      <button
        type="button"
        onClick={confirmDelete ? remove : () => setConfirmDelete(true)}
        disabled={busy || !online}
        className="w-full rounded-xl border border-red-200 py-3 text-sm font-medium text-red-700 disabled:opacity-50"
      >
        {confirmDelete ? 'Tap again to delete' : 'Delete'}
      </button>
    </div>
  )
}
