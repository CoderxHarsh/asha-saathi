// Everything specific to the problem statement on the frontend lives here.
// vite.config.js reads the name/colour for the installable app manifest.
// The current values are for ASHA health-worker visit notes (see backend/app/domain.py for the matching prompt).

export const APP_NAME = 'ASHA Saathi'
export const APP_SHORT_NAME = 'ASHA Saathi'
export const APP_DESCRIPTION = 'Speak a home-visit note in Hindi, Hinglish or English and get a clean visit record.'
export const THEME_COLOR = '#0f766e' // keep in sync with --color-brand in index.css

// Spoken language sent to the backend: '' = backend default (auto-detect), or 'hi', 'kn', 'en'...
export const LANGUAGE = ''

// 'hold' = hold the button while speaking, 'tap' = tap to start / tap to stop.
// Users can switch on screen; this is the starting mode.
export const DEFAULT_RECORD_MODE = 'hold'
export const MAX_RECORDING_SECONDS = 120

// Optional nicer labels for fields in the backend's result JSON.
// Fields not listed are labelled automatically: "follow_up" -> "Follow up".
export const FIELD_LABELS = {
  patient_name: 'Patient',
  summary: 'Visit summary',
  follow_up: 'Next step',
}

// Result field (a list) where the backend puts anything ambiguous or possibly misheard.
// It is shown as a "please check" notice with a Recheck button instead of as a normal field.
export const REVIEW_FIELD = 'unclear'

export const TEXT = {
  recordTab: 'Record',
  historyTab: 'History',
  holdToTalk: 'Hold to talk',
  releaseToSend: 'Release to send',
  waitForMic: 'Wait…',
  tapToStart: 'Tap to start',
  tapToStop: 'Tap to stop',
  keyboardHint: 'or hold Space',
  processing: 'Processing…',
  transcribing: 'Listening to your recording…',
  fillingIn: 'Filling in the details…',
  reviewTitle: 'Please check before using',
  sttUnsure: 'Speech recognition was unsure about:',
  aiUnclear: 'Possibly misheard or ambiguous:',
  recheck: 'Recheck carefully',
  rechecking: 'Rechecking…',
  rechecked: 'Rechecked carefully',
  savedOffline: 'Saved on this phone. It will be processed when you are back online.',
  waitingRetry: 'Saved. The server is busy, retrying automatically.',
  emptyHistory: 'Nothing here yet. Record your first visit note.',
  typeTitle: 'No mic? Type the visit note',
  typePlaceholder: 'e.g. Sunita, 7 mahine garbhvati, BP 140/90, agle hafte PHC',
  typeSubmit: 'Make record',
  trySample: 'Try a sample note',
  demoMode: 'Demo mode: AI key not set. Results come from a simple rule-based parser.',
  sttKeyMissing: 'Voice needs a speech-to-text key (SARVAM_API_KEY or GROQ_API_KEY), which is not set. Type the note below or try a sample.',
  keyHint: 'Add the keys to .env and restart for full voice + AI.',
  rulesLabel: 'Rule-based (demo)',
  transcript: 'What you said',
  result: 'Result',
}
