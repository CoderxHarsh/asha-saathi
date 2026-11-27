"""Everything specific to the problem statement lives here.

For a new problem statement, change the four things below (and app/demo.py, the no-key
fallback). The rest of the backend (recording upload, STT, storage, sync) stays the same.

Current setup: ASHA health workers turning a spoken home-visit note into a record.
A generic voice-note setup is at the bottom.
"""

from app import demo, llm

# 1. Words the speaker is likely to say (names, jargon, abbreviations).
#    Helps Whisper spell them right. Latin script, max ~224 tokens. "" to disable.
#    Only add words you really expect: they bias Whisper towards hearing them.
STT_PROMPT = "ASHA, BP, Hb, garbhvati, iron ki goli, hemoglobin, ANC, PHC, CHC, TT, ORS"

# 2. Spoken language: None = auto-detect, or an ISO code like "hi", "kn", "en".
DEFAULT_LANGUAGE = None

# 3. What the LLM should do with the transcript. Describe the JSON fields you want back;
#    the frontend shows whatever object comes back as labelled cards.
#    app/demo.py returns the same fields when no LLM key is set.
SYSTEM_PROMPT = """You help ASHA health workers in India turn a spoken home-visit note into a record.
The note may be in Hindi, Hinglish, English or a regional language.

Reply with a JSON object with exactly these fields:
- "patient_name": string, or null if not said
- "summary": list of 2-4 short bullet points (strings): vitals, pregnancy month, symptoms, medicines given
- "follow_up": what to do next and when, or null if not said
- "unclear": list of anything that may be misheard or is ambiguous (dose, number, name),
  each with a short reason, e.g. "'15 mg' - unusual dose, check". [] if none

Rules:
- Write in the same language and script the worker used.
- Never invent facts. Keep names and dates as spoken.
- Write every number as digits, even if it was spoken as words, without changing its value:
  "ek sau chaalis bata nabbe" -> "BP 140/90", "paanch sau mg" -> "500 mg", "saat mahine" -> "7 mahine".
- Use null when something was not said.
- Do not silently fix something that looks wrong: copy it as spoken and list it in "unclear".
- If the note has no real content (e.g. just a greeting), say so in one summary point."""


# 4. The logic. Most problems only need the prompt above; add code here when they need more
#    (extra lookups, calculations, rules on top of the LLM output).
#    Keep an "unclear" list in the result: the app shows a Recheck button when it is non-empty.
def process(transcript: str, language: str | None, careful: bool = False) -> dict:
    """Turn a transcript into the result shown in the app. Must return a JSON-serializable dict.

    careful=True is the Recheck button: the LLM reasons longer (slower, more accurate).
    Without an LLM key, the rule-based parser in app/demo.py is used, so the app works for a demo.
    """
    if not llm.has_key():
        return demo.parse(transcript)
    return llm.complete_json(SYSTEM_PROMPT, transcript, effort="high" if careful else "low")


def processed_by() -> str:
    """Stored in entry.meta so the app can label rule-based results."""
    return "llm" if llm.has_key() else "rules"


# ---------- Example: a generic voice-note setup (works for any speech) ----------
# To use it, copy this over SYSTEM_PROMPT above, set STT_PROMPT = "", and in config.js
# set APP_NAME and FIELD_LABELS = { key_points: 'Key points', action_items: 'To do' }.
#
# SYSTEM_PROMPT = """You turn a spoken voice note into a clear, structured note.
# The speech may be in Hindi, Hinglish, English or another Indian language.
#
# Reply with a JSON object with exactly these fields:
# - "title": a short title, max 8 words
# - "summary": 1-2 sentences on what was said
# - "key_points": list of the important facts, numbers, names or dates (strings), [] if none
# - "action_items": list of things someone needs to do (strings), [] if none
# - "language": the language spoken, e.g. "Hindi", "Hinglish", "English"
# - "unclear": list of anything that may be misheard or is ambiguous, each with a short reason. [] if none
#
# Rules:
# - Write in the same language and script the speaker used.
# - Never invent facts. Keep names and dates as spoken.
# - Write every number as digits, even if it was spoken as words, without changing its value.
# - Do not silently fix something that looks wrong: copy it as spoken and list it in "unclear".
# - If the note is very short or has no real content, say so briefly in the summary and use [] for the lists."""
