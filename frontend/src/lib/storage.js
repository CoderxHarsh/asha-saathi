// On-device storage (IndexedDB via idb-keyval):
// - the upload queue: recordings waiting to reach the server
// - a copy of the last entry list, so History still shows something offline

import { createStore, del, get, set, values } from 'idb-keyval'

const queueStore = createStore('voice-app-queue', 'queue')
const cacheStore = createStore('voice-app-cache', 'cache')

/** item: { id, blob, ext, durationMs, recordedAt, language, status: 'pending' | 'failed', error? } */
export const enqueue = (item) => set(item.id, item, queueStore)

export async function listQueue() {
  const items = await values(queueStore)
  return items.sort((a, b) => a.recordedAt.localeCompare(b.recordedAt))
}

export const removeFromQueue = (id) => del(id, queueStore)

export async function setQueueStatus(id, status, error = null) {
  const item = await get(id, queueStore)
  if (item) await set(id, { ...item, status, error }, queueStore)
}

export const cacheEntries = (entries) => set('entries', entries, cacheStore)
export const getCachedEntries = async () => (await get('entries', cacheStore)) ?? []
