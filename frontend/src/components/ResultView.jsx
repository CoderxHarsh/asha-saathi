import { FIELD_LABELS, REVIEW_FIELD } from '../config.js'

// Renders whatever JSON the backend's process() returns, so changing the prompt
// needs no UI work: objects become labelled fields, string lists become bullets.

export const humanize = (key) =>
  FIELD_LABELS[key] ??
  key
    .replace(/[_-]+/g, ' ')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/^./, (c) => c.toUpperCase())

const isEmpty = (v) => v === null || v === undefined || v === '' || (Array.isArray(v) && v.length === 0)

function Value({ value }) {
  if (isEmpty(value)) return <span className="text-slate-400">—</span>
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'

  if (Array.isArray(value)) {
    if (value.every((v) => typeof v !== 'object' || v === null)) {
      return (
        <ul className="list-disc space-y-1 pl-5">
          {value.map((v, i) => (
            <li key={i}>{String(v)}</li>
          ))}
        </ul>
      )
    }
    return (
      <div className="space-y-2">
        {value.map((v, i) => (
          <div key={i} className="rounded-lg border border-slate-200 p-3">
            <Value value={v} />
          </div>
        ))}
      </div>
    )
  }

  if (typeof value === 'object') return <Fields data={value} />
  return <span className="whitespace-pre-wrap">{String(value)}</span>
}

function Fields({ data }) {
  return (
    <dl className="space-y-3">
      {Object.entries(data).map(([key, value]) => (
        <div key={key}>
          <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{humanize(key)}</dt>
          <dd className="mt-0.5 text-slate-900">
            <Value value={value} />
          </dd>
        </div>
      ))}
    </dl>
  )
}

export default function ResultView({ result }) {
  // The review field is shown by ReviewNotice instead, with a Recheck button.
  const { [REVIEW_FIELD]: _review, ...fields } = result ?? {}
  return <Fields data={fields} />
}

/** One-line preview for lists: the first non-empty text found in the result. */
export function previewText(result, fallback = '') {
  for (const value of Object.values(result ?? {})) {
    if (typeof value === 'string' && value) return value
    if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  }
  return fallback
}
