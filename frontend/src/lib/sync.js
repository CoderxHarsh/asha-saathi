// Uploads queued recordings, oldest first.
// - success: removed from the queue
// - offline / rate limit / server down: stop and try again later (nothing lost)
// - other errors (bad audio, misconfigured server): marked failed so the user can retry or delete

import { api, isRetryable } from './api.js'
import { listQueue, removeFromQueue, setQueueStatus } from './storage.js'

let running = null
let rerun = false

async function uploadAll(onEvent) {
  for (const item of await listQueue()) {
    if (item.status === 'failed') continue
    const startedAt = performance.now()
    try {
      const entry = await api.createEntry(item, (stt) => onEvent({ type: 'transcript', item, stt }))
      await removeFromQueue(item.id)
      // clientMs includes upload time: what the user actually waited.
      onEvent({ type: 'synced', item, entry, clientMs: Math.round(performance.now() - startedAt) })
    } catch (error) {
      if (isRetryable(error)) {
        onEvent({ type: 'waiting', item, error })
        return
      }
      await setQueueStatus(item.id, 'failed', error.message)
      onEvent({ type: 'failed', item, error })
    }
  }
}

/**
 * onEvent receives { type: 'transcript' | 'synced' | 'waiting' | 'failed', item, stt?, entry?, clientMs?, error? }.
 * Calling this while a sync is running makes that sync go round once more,
 * so a recording made mid-sync is not left waiting for the next retry.
 */
export function syncQueue(onEvent) {
  if (running) {
    rerun = true
    return running
  }
  running = (async () => {
    try {
      do {
        rerun = false
        await uploadAll(onEvent)
      } while (rerun)
    } finally {
      running = null
    }
  })()
  return running
}
