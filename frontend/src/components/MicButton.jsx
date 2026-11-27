import { useEffect } from 'react'

import { TEXT } from '../config.js'

const formatTime = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`

const isTyping = (el) => el?.tagName === 'TEXTAREA' || el?.tagName === 'INPUT' || el?.isContentEditable

function MicIcon({ className }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className={className} aria-hidden="true">
      <rect x="9" y="2" width="6" height="12" rx="3" fill="currentColor" />
      <path d="M5 10v1a7 7 0 0 0 14 0v-1M12 18v4M8 22h8" />
    </svg>
  )
}

/**
 * Big mic button. mode 'hold': press and hold while speaking. mode 'tap': tap to start, tap to stop.
 * Space bar does the same on a laptop (handy for demos).
 */
export default function MicButton({ mode, recorder, maxSeconds }) {
  const { state, elapsed, start, stop } = recorder
  const active = state !== 'idle'

  useEffect(() => {
    const down = (e) => {
      if (e.code !== 'Space' || e.repeat || isTyping(e.target)) return
      e.preventDefault()
      if (mode === 'tap' && active) stop()
      else start()
    }
    const up = (e) => {
      if (e.code === 'Space' && mode === 'hold' && !isTyping(e.target)) stop()
    }
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
    }
  }, [mode, active, start, stop])

  const handlers =
    mode === 'hold'
      ? {
          onPointerDown: (e) => {
            e.preventDefault()
            e.currentTarget.setPointerCapture(e.pointerId)
            start()
          },
          onPointerUp: stop,
          onPointerCancel: stop,
        }
      : { onClick: () => (active ? stop() : start()) }

  const recording = state === 'recording'
  const label =
    state === 'starting'
      ? TEXT.waitForMic
      : mode === 'hold'
        ? recording ? TEXT.releaseToSend : TEXT.holdToTalk
        : recording ? TEXT.tapToStop : TEXT.tapToStart

  // Red only once audio is really being captured, so people know when to start speaking.
  const colour = recording
    ? 'scale-105 bg-red-600'
    : state === 'starting'
      ? 'bg-amber-500'
      : 'bg-brand hover:bg-brand-dark active:scale-95'

  return (
    <div className="flex flex-col items-center gap-4">
      <div className="relative">
        {recording && <span className="absolute inset-0 animate-ping rounded-full bg-red-400 opacity-40" />}
        <button
          type="button"
          aria-label={label}
          aria-pressed={active}
          onContextMenu={(e) => e.preventDefault()}
          className={`relative flex size-36 touch-none select-none items-center justify-center rounded-full text-white shadow-lg transition focus:outline-none focus-visible:ring-4 focus-visible:ring-brand-soft ${colour}`}
          {...handlers}
        >
          <MicIcon className="size-14" />
        </button>
      </div>
      <div className="text-center">
        <p className="text-lg font-semibold">{label}</p>
        <p className="h-5 text-sm tabular-nums text-slate-500">
          {recording
            ? `${formatTime(elapsed)} / ${formatTime(maxSeconds)}`
            : state === 'idle' && <span className="hidden sm:inline">{TEXT.keyboardHint}</span>}
        </p>
      </div>
    </div>
  )
}
