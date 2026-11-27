import { useCallback, useEffect, useRef, useState } from 'react'

// First supported format wins. Chrome/Android/Firefox give webm, Safari/iOS gives mp4.
const FORMATS = [
  ['audio/webm;codecs=opus', 'webm'],
  ['audio/webm', 'webm'],
  ['audio/mp4', 'mp4'],
  ['audio/ogg;codecs=opus', 'ogg'],
]
const MIN_DURATION_MS = 600 // anything shorter is an accidental tap
const BITRATE = 48000 // ~360 KB per minute: clear speech for accuracy, still fine on 3G
// Opening the mic takes a few hundred ms, and words spoken in that gap are lost
// ("hello" -> "llo" -> "I know"). So the mic stays open between recordings and is
// released after this long idle, or as soon as the tab is hidden.
const KEEP_MIC_OPEN_MS = 60_000

const MIC_CONSTRAINTS = {
  audio: {
    channelCount: 1,
    echoCancellation: false, // meant for calls; can smear dictated speech
    noiseSuppression: true,
    autoGainControl: true,
  },
}

function pickFormat() {
  if (typeof MediaRecorder === 'undefined') return null
  return FORMATS.find(([type]) => MediaRecorder.isTypeSupported(type)) ?? ['', 'webm']
}

const isLive = (stream) => stream?.getAudioTracks().some((t) => t.readyState === 'live')

/**
 * Microphone recording. state: 'idle' | 'starting' (waiting for the mic) | 'recording'.
 * onDone({ blob, ext, durationMs }) is called when a usable recording finishes.
 */
export function useRecorder({ maxSeconds, onDone }) {
  const [state, setState] = useState('idle')
  const [elapsed, setElapsed] = useState(0)
  const [error, setError] = useState(null)
  const session = useRef({})
  const mic = useRef({ stream: null, releaseTimer: null })
  const onDoneRef = useRef(onDone)

  useEffect(() => {
    onDoneRef.current = onDone
  }, [onDone])

  const releaseMic = useCallback(() => {
    clearTimeout(mic.current.releaseTimer)
    if (session.current.active) return // never cut a recording short
    mic.current.stream?.getTracks().forEach((t) => t.stop())
    mic.current.stream = null
  }, [])

  const getMic = async () => {
    clearTimeout(mic.current.releaseTimer)
    if (!isLive(mic.current.stream)) {
      mic.current.stream = await navigator.mediaDevices.getUserMedia(MIC_CONSTRAINTS)
    }
    return mic.current.stream
  }

  const stop = useCallback(() => {
    const s = session.current
    if (s.recorder?.state === 'recording') s.recorder.stop()
    else s.stopRequested = true // released before the mic was ready
  }, [])

  const start = useCallback(async () => {
    if (session.current.active) return
    setError(null)
    const format = pickFormat()
    if (!format || !navigator.mediaDevices?.getUserMedia) {
      setError('Recording is not supported in this browser. Use Chrome, or open the app over https.')
      return
    }
    const s = (session.current = { active: true, chunks: [] })
    setState('starting')

    let stream
    try {
      stream = await getMic()
    } catch (e) {
      session.current = {}
      setState('idle')
      setError(e.name === 'NotAllowedError' ? 'Microphone permission was denied.' : 'Could not open the microphone.')
      return
    }

    const finish = () => {
      clearInterval(s.timer)
      session.current = {}
      setState('idle')
      setElapsed(0)
      mic.current.releaseTimer = setTimeout(releaseMic, KEEP_MIC_OPEN_MS)
    }

    if (s.stopRequested) {
      finish()
      setError('Released too early. Wait for the button to turn red, then speak.')
      return
    }

    const [mimeType, ext] = format
    const recorder = new MediaRecorder(stream, { ...(mimeType && { mimeType }), audioBitsPerSecond: BITRATE })
    recorder.ondataavailable = (e) => e.data.size && s.chunks.push(e.data)
    recorder.onstop = () => {
      const durationMs = Date.now() - s.startedAt
      const blob = new Blob(s.chunks, { type: recorder.mimeType || mimeType })
      finish()
      if (durationMs < MIN_DURATION_MS || !blob.size) {
        setError('Too short, try again.')
        return
      }
      onDoneRef.current?.({ blob, ext, durationMs })
    }

    Object.assign(s, { recorder, startedAt: Date.now() })
    recorder.start()
    setState('recording')
    navigator.vibrate?.(40) // "speak now" cue on Android
    s.timer = setInterval(() => {
      const seconds = Math.floor((Date.now() - s.startedAt) / 1000)
      setElapsed(seconds)
      if (seconds >= maxSeconds) stop()
    }, 250)
  }, [maxSeconds, stop, releaseMic])

  // Free the mic when the app goes to the background, and on unmount.
  useEffect(() => {
    const onVisibility = () => document.hidden && releaseMic()
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      document.removeEventListener('visibilitychange', onVisibility)
      clearInterval(session.current.timer)
      clearTimeout(mic.current.releaseTimer)
      mic.current.stream?.getTracks().forEach((t) => t.stop())
    }
  }, [releaseMic])

  return { state, elapsed, error, start, stop }
}
