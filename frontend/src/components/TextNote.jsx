import { useState } from 'react'

import { LANGUAGE, TEXT } from '../config.js'
import { api } from '../lib/api.js'

/**
 * Type a note instead of speaking it, or send a ready-made sample.
 * Needs no speech-to-text key, so the app can be tried with no keys at all.
 */
export default function TextNote({ online, onStart, onDone, onError }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [samples, setSamples] = useState(null)
  const [next, setNext] = useState(0)

  const submit = async (transcript) => {
    const id = crypto.randomUUID()
    setBusy(true)
    onStart(id)
    try {
      onDone(id, await api.createTextEntry({ id, transcript, recordedAt: new Date().toISOString(), language: LANGUAGE }))
      setText('')
    } catch (e) {
      onError(id, e.message)
    } finally {
      setBusy(false)
    }
  }

  const trySample = async () => {
    try {
      const list = samples ?? (await api.samples())
      setSamples(list)
      if (!list.length) return
      setNext((next + 1) % list.length)
      submit(list[next % list.length])
    } catch (e) {
      onError(null, e.message)
    }
  }

  const disabled = busy || !online

  return (
    <section className="w-full space-y-2">
      <label htmlFor="typed-note" className="text-sm font-semibold text-slate-500">
        {TEXT.typeTitle}
      </label>
      <textarea
        id="typed-note"
        rows={3}
        value={text}
        placeholder={TEXT.typePlaceholder}
        onChange={(e) => setText(e.target.value)}
        className="w-full rounded-xl border border-slate-300 bg-white p-3 focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand-soft"
      />
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => submit(text.trim())}
          disabled={disabled || !text.trim()}
          className="flex-1 rounded-xl bg-brand py-2.5 text-sm font-semibold text-white disabled:opacity-50"
        >
          {busy ? TEXT.processing : TEXT.typeSubmit}
        </button>
        <button
          type="button"
          onClick={trySample}
          disabled={disabled}
          className="flex-1 rounded-xl border border-brand py-2.5 text-sm font-semibold text-brand disabled:opacity-50"
        >
          {TEXT.trySample}
        </button>
      </div>
    </section>
  )
}
