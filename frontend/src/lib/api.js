// Thin wrapper around the backend. Every failure becomes an ApiError with an HTTP status
// (0 = network down), so callers can decide whether to retry.

// Unset in a production build (Docker) = same origin: the backend serves this app on its own port.
// Local dev defaults to the backend on :8000 ("localhost" can add ~2 s per request on Windows).
const API_URL = (import.meta.env.VITE_API_URL ?? (import.meta.env.DEV ? 'http://127.0.0.1:8000' : '')).replace(/\/$/, '')

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

// Worth retrying later: offline, rate limited, or provider/server temporarily down.
const RETRYABLE = new Set([0, 429, 502, 503, 504])
export const isRetryable = (error) => error instanceof ApiError && RETRYABLE.has(error.status)

async function send(path, options) {
  try {
    return await fetch(API_URL + path, options)
  } catch {
    throw new ApiError('Cannot reach the server', 0)
  }
}

async function throwIfFailed(res) {
  if (res.ok) return
  const body = await res.json().catch(() => null)
  const detail = body?.detail
  throw new ApiError(typeof detail === 'string' ? detail : `Request failed (${res.status})`, res.status)
}

async function request(path, options = {}) {
  const res = await send(path, options)
  await throwIfFailed(res)
  return res.json()
}

/** Calls onEvent for each line of a newline-delimited JSON response as it arrives. */
async function readNdjson(res, onEvent) {
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })
      let newline
      while ((newline = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, newline).trim()
        buffer = buffer.slice(newline + 1)
        if (line) onEvent(JSON.parse(line))
      }
      if (done) break
    }
  } catch (e) {
    if (e instanceof ApiError) throw e
    throw new ApiError('Connection dropped', 0) // retryable: the server saves nothing half-done
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer))
}

const json = (method, data) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(data),
})

export const api = {
  health: () => request('/health'),

  /**
   * Upload a recording; the backend transcribes, processes and saves it. Safe to retry with the same id.
   * onTranscript({ transcript, language, low_confidence }) fires as soon as speech-to-text is done,
   * before the AI step finishes. Resolves with the saved entry.
   */
  async createEntry({ id, blob, ext, recordedAt, language, durationMs }, onTranscript) {
    const form = new FormData()
    form.append('audio', blob, `recording.${ext}`)
    form.append('id', id)
    form.append('recorded_at', recordedAt)
    if (language) form.append('language', language)
    // Lets the backend send clips that are too long for the primary STT straight to the fallback.
    if (durationMs) form.append('duration_ms', String(Math.round(durationMs)))

    const res = await send('/entries', { method: 'POST', body: form })
    await throwIfFailed(res)
    let entry = null
    await readNdjson(res, (event) => {
      if (event.type === 'transcript') onTranscript?.(event)
      else if (event.type === 'error') throw new ApiError(event.detail, event.status)
      else if (event.type === 'entry') entry = event.entry
    })
    if (!entry) throw new ApiError('Server response ended early', 0)
    return entry
  },

  /** A typed note instead of a recording (no speech-to-text). Safe to retry with the same id. */
  createTextEntry: ({ id, transcript, recordedAt, language }) =>
    request('/entries/text', json('POST', { id, transcript, recorded_at: recordedAt, language: language || null })),

  /** Example notes for the "Try a sample" button. */
  samples: () => request('/samples'),

  /** Re-run the AI step with more careful reasoning (slower, more accurate). */
  recheckEntry: (id) => request(`/entries/${id}/recheck`, { method: 'POST' }),

  listEntries: () => request('/entries'),
  updateEntry: (id, transcript) => request(`/entries/${id}`, json('PATCH', { transcript })),
  deleteEntry: (id) => request(`/entries/${id}`, { method: 'DELETE' }),
}
