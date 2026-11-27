import { TEXT } from '../config.js'
import { formatDate } from '../lib/format.js'
import { previewText } from './ResultView.jsx'
import { reviewItems } from './ReviewNotice.jsx'

const needsCheck = (entry) => {
  const { sttUnsure, aiUnclear } = reviewItems(entry)
  return (sttUnsure.length > 0 || aiUnclear.length > 0) && !entry.meta?.rechecked
}

/** Recordings still on the phone (queue) on top, then saved entries from the server. */
export default function History({ queue, entries, onOpen, onRetry, onDiscard }) {
  if (!queue.length && !entries.length) {
    return <p className="py-16 text-center text-slate-500">{TEXT.emptyHistory}</p>
  }

  return (
    <div className="space-y-3">
      {queue.map((item) => (
        <div key={item.id} className="rounded-2xl bg-white p-4 shadow-sm ring-1 ring-slate-200">
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm text-slate-500">{formatDate(item.recordedAt)}</span>
            {item.status === 'failed' ? (
              <span className="rounded-full bg-red-50 px-2 py-0.5 text-xs font-medium text-red-700">Failed</span>
            ) : (
              <span className="rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-700">Waiting to upload</span>
            )}
          </div>
          {item.status === 'failed' && (
            <>
              <p className="mt-2 text-sm text-red-700">{item.error}</p>
              <div className="mt-3 flex gap-2">
                <button type="button" onClick={() => onRetry(item.id)} className="rounded-lg bg-brand px-3 py-1.5 text-sm font-medium text-white">
                  Retry
                </button>
                <button type="button" onClick={() => onDiscard(item.id)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
                  Discard
                </button>
              </div>
            </>
          )}
        </div>
      ))}

      {entries.map((entry) => (
        <button
          key={entry.id}
          type="button"
          onClick={() => onOpen(entry)}
          className="block w-full rounded-2xl bg-white p-4 text-left shadow-sm ring-1 ring-slate-200 transition hover:ring-brand"
        >
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm text-slate-500">{formatDate(entry.recorded_at || entry.created_at)}</span>
            {needsCheck(entry) && (
              <span className="rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-700">⚠ Check</span>
            )}
          </div>
          <p className="mt-1 line-clamp-2 font-medium">{previewText(entry.result, entry.transcript)}</p>
        </button>
      ))}
    </div>
  )
}
