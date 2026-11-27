import { useCallback, useEffect, useRef, useState } from 'react'

import EntryDetail from './components/EntryDetail.jsx'
import History from './components/History.jsx'
import MicButton from './components/MicButton.jsx'
import ResultView from './components/ResultView.jsx'
import ReviewNotice, { Timings } from './components/ReviewNotice.jsx'
import TextNote from './components/TextNote.jsx'
import { APP_NAME, DEFAULT_RECORD_MODE, LANGUAGE, MAX_RECORDING_SECONDS, TEXT } from './config.js'
import { useOnline } from './hooks/useOnline.js'
import { useRecorder } from './hooks/useRecorder.js'
import { api } from './lib/api.js'
import { cacheEntries, enqueue, getCachedEntries, listQueue, removeFromQueue, setQueueStatus } from './lib/storage.js'
import { syncQueue } from './lib/sync.js'

const RETRY_EVERY_MS = 30_000
const MODE_KEY = 'record-mode'

function loadMode() {
  try {
    return localStorage.getItem(MODE_KEY) || DEFAULT_RECORD_MODE
  } catch {
    return DEFAULT_RECORD_MODE
  }
}

function saveMode(mode) {
  try {
    localStorage.setItem(MODE_KEY, mode)
  } catch {
    // private mode / storage blocked: the choice just isn't remembered
  }
}

export default function App() {
  const online = useOnline()
  const [tab, setTab] = useState('record')
  const [mode, setMode] = useState(loadMode)
  const [queue, setQueue] = useState([])
  const [entries, setEntries] = useState([])
  const [selected, setSelected] = useState(null)
  // The most recent recording or typed note:
  // { id, status: processing|transcribed|offline|waiting|done|failed|error|nokey, typed?, stt?, entry?, clientMs?, error? }
  const [latest, setLatest] = useState(null)
  const latestId = useRef(null)
  const entriesLoaded = useRef(false)
  // /health: which API keys are set. null until known (e.g. offline), then nothing is blocked.
  const [health, setHealth] = useState(null)
  const sttReady = !health || health.stt.key_configured || Boolean(health.stt.fallback_key_configured)
  const sttReadyRef = useRef(sttReady)
  sttReadyRef.current = sttReady

  const refreshQueue = useCallback(async () => setQueue(await listQueue()), [])

  const refreshEntries = useCallback(async () => {
    try {
      setEntries(await api.listEntries())
    } catch {
      setEntries(await getCachedEntries()) // offline: show the last copy we had
    }
    entriesLoaded.current = true
  }, [])

  // Keep an offline copy of whatever the list currently shows.
  useEffect(() => {
    if (entriesLoaded.current) cacheEntries(entries)
  }, [entries])

  const upsertEntry = useCallback((entry) => {
    setEntries((prev) =>
      prev.some((e) => e.id === entry.id) ? prev.map((e) => (e.id === entry.id ? entry : e)) : [entry, ...prev],
    )
  }, [])

  const sync = useCallback(async () => {
    await syncQueue((event) => {
      if (event.type === 'synced') upsertEntry(event.entry)
      if (event.item.id !== latestId.current) return
      const { id } = event.item
      if (event.type === 'transcript') setLatest({ id, status: 'transcribed', stt: event.stt })
      else if (event.type === 'synced') setLatest({ id, status: 'done', entry: event.entry, clientMs: event.clientMs })
      else setLatest({ id, status: event.type, error: event.error?.message })
    })
    await refreshQueue()
  }, [refreshQueue, upsertEntry])

  // Load on start; upload whenever we come back online; keep retrying in the background.
  useEffect(() => {
    refreshQueue()
    refreshEntries()
  }, [refreshQueue, refreshEntries])

  useEffect(() => {
    if (online) api.health().then(setHealth).catch(() => {})
  }, [online])

  useEffect(() => {
    if (online) sync().then(refreshEntries)
  }, [online, sync, refreshEntries])

  useEffect(() => {
    const timer = setInterval(() => navigator.onLine && sync(), RETRY_EVERY_MS)
    return () => clearInterval(timer)
  }, [sync])

  const onRecorded = useCallback(
    async ({ blob, ext, durationMs }) => {
      // No speech-to-text key: queuing would only fail, so say so and point to typing instead.
      if (!sttReadyRef.current) {
        latestId.current = null
        setLatest({ id: null, status: 'nokey' })
        return
      }
      const item = {
        id: crypto.randomUUID(),
        blob,
        ext,
        durationMs,
        recordedAt: new Date().toISOString(),
        language: LANGUAGE,
        status: 'pending',
      }
      // Saved on the phone first, so nothing is lost if the upload fails.
      await enqueue(item)
      latestId.current = item.id
      setLatest({ id: item.id, status: navigator.onLine ? 'processing' : 'offline' })
      await refreshQueue()
      if (navigator.onLine) sync()
    },
    [refreshQueue, sync],
  )

  const recorder = useRecorder({ maxSeconds: MAX_RECORDING_SECONDS, onDone: onRecorded })

  const changeMode = (next) => {
    setMode(next)
    saveMode(next)
  }

  const retry = async (id) => {
    await setQueueStatus(id, 'pending')
    await refreshQueue()
    sync()
  }

  const discard = async (id) => {
    await removeFromQueue(id)
    refreshQueue()
  }

  const onEntryChanged = (entry) => {
    upsertEntry(entry)
    setSelected(entry)
    if (latest?.id === entry.id) setLatest({ ...latest, status: 'done', entry })
  }

  // Typed notes and samples skip the queue: they need a connection and finish in one request.
  const typed = {
    onStart: (id) => {
      latestId.current = id
      setLatest({ id, status: 'processing', typed: true })
    },
    onDone: (id, entry) => {
      upsertEntry(entry)
      if (latestId.current === id) setLatest({ id, status: 'done', entry })
    },
    onError: (id, error) => {
      if (id === null || latestId.current === id) setLatest({ id, status: 'error', error })
    },
  }

  const onEntryDeleted = (id) => {
    setEntries((prev) => prev.filter((e) => e.id !== id))
    setSelected(null)
    if (latest?.id === id) setLatest(null)
  }

  const pending = queue.length

  return (
    <div className="mx-auto flex min-h-screen max-w-xl flex-col px-4 pb-[env(safe-area-inset-bottom)]">
      <header className="flex items-center justify-between gap-3 py-4">
        <h1 className="truncate text-lg font-bold">{APP_NAME}</h1>
        <div className="flex shrink-0 items-center gap-3 text-sm">
          {pending > 0 && (
            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">{pending} pending</span>
          )}
          <span className="flex items-center gap-1.5 text-slate-600">
            <span className={`size-2.5 rounded-full ${online ? 'bg-emerald-500' : 'bg-slate-400'}`} />
            {online ? 'Online' : 'Offline'}
          </span>
        </div>
      </header>

      {health && (health.demo_mode || !sttReady) && (
        <div className="mb-4 space-y-1 rounded-xl border border-sky-200 bg-sky-50 p-3 text-sm text-sky-900">
          {health.demo_mode && <p className="font-medium">{TEXT.demoMode}</p>}
          {!sttReady && <p>{TEXT.sttKeyMissing}</p>}
          <p className="text-sky-700">{TEXT.keyHint}</p>
        </div>
      )}

      {!selected && (
        <nav className="grid grid-cols-2 rounded-xl bg-slate-200/70 p-1 text-sm font-medium">
          {[
            ['record', TEXT.recordTab],
            ['history', TEXT.historyTab],
          ].map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setTab(key)}
              className={`rounded-lg py-2 transition ${tab === key ? 'bg-white shadow-sm' : 'text-slate-600'}`}
            >
              {label}
            </button>
          ))}
        </nav>
      )}

      <main className="flex-1 py-6">
        {selected ? (
          <EntryDetail
            key={selected.id}
            entry={selected}
            online={online}
            onBack={() => setSelected(null)}
            onChange={onEntryChanged}
            onDelete={onEntryDeleted}
          />
        ) : tab === 'record' ? (
          <div className="flex flex-col items-center gap-8">
            <div className="flex rounded-full bg-slate-200/70 p-1 text-xs font-medium">
              {[
                ['hold', 'Hold to talk'],
                ['tap', 'Tap to start/stop'],
              ].map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  disabled={recorder.state !== 'idle'}
                  onClick={() => changeMode(key)}
                  className={`rounded-full px-3 py-1.5 transition ${mode === key ? 'bg-white shadow-sm' : 'text-slate-600'}`}
                >
                  {label}
                </button>
              ))}
            </div>

            <MicButton mode={mode} recorder={recorder} maxSeconds={MAX_RECORDING_SECONDS} />

            {recorder.error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{recorder.error}</p>}

            {latest && recorder.state === 'idle' && (
              <LatestResult latest={latest} online={online} onOpen={setSelected} onChange={onEntryChanged} />
            )}

            {recorder.state === 'idle' && <TextNote online={online} {...typed} />}
          </div>
        ) : (
          <History queue={queue} entries={entries} onOpen={setSelected} onRetry={retry} onDiscard={discard} />
        )}
      </main>
    </div>
  )
}

function Spinner({ label }) {
  return (
    <div className="flex items-center gap-3 text-slate-600">
      <span className="size-5 animate-spin rounded-full border-2 border-brand border-t-transparent" />
      {label}
    </div>
  )
}

function TranscriptBlock({ text }) {
  return (
    <div>
      <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{TEXT.transcript}</p>
      <p className="mt-1 text-slate-700">{text}</p>
    </div>
  )
}

function LatestResult({ latest, online, onOpen, onChange }) {
  const box = 'w-full rounded-2xl bg-white p-5 shadow-sm ring-1 ring-slate-200'

  if (latest.status === 'processing') {
    return (
      <div className={box}>
        <Spinner label={latest.typed ? TEXT.fillingIn : TEXT.transcribing} />
      </div>
    )
  }
  if (latest.status === 'nokey') {
    return <p className={`${box} text-slate-700`}>{TEXT.sttKeyMissing}</p>
  }
  if (latest.status === 'error') {
    return <p className={`${box} text-red-700`}>{latest.error}</p>
  }
  // Speech-to-text is done: show the words now, the AI fields follow.
  if (latest.status === 'transcribed') {
    return (
      <section className={`${box} space-y-4`}>
        <TranscriptBlock text={latest.stt.transcript} />
        <Spinner label={TEXT.fillingIn} />
      </section>
    )
  }
  if (latest.status === 'offline' || latest.status === 'waiting') {
    return (
      <p className={`${box} text-slate-600`}>{latest.status === 'offline' ? TEXT.savedOffline : TEXT.waitingRetry}</p>
    )
  }
  if (latest.status === 'failed') {
    return <p className={`${box} text-red-700`}>{latest.error} — retry it from History.</p>
  }

  const { entry } = latest
  return (
    <div className="w-full space-y-3">
      <ReviewNotice entry={entry} online={online} onRechecked={onChange} />
      <section className={`${box} space-y-4`}>
        <ResultView result={entry.result} />
        <div className="border-t border-slate-100 pt-3">
          <TranscriptBlock text={entry.transcript} />
        </div>
        <div className="flex items-center justify-between gap-3">
          <button type="button" onClick={() => onOpen(entry)} className="text-sm font-medium text-brand hover:underline">
            Edit or fix a word →
          </button>
          <Timings timings={entry.meta?.timings} clientMs={latest.clientMs} rules={entry.meta?.processed_by === 'rules'} />
        </div>
      </section>
    </div>
  )
}
