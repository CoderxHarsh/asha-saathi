"""No-key demo mode for ASHA visit notes.

When no LLM key is set, domain.process() uses parse() below instead of the LLM, so the app
still turns a note into a record (just less cleverly). It returns the same fields as the
LLM prompt in domain.py, so the frontend needs no special case.

Also here: sample notes for the "Try a sample" button, and seed entries so History is not
empty on a fresh install. Like domain.py, this file is problem-specific.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone

from app import db

# Typed samples for the "Try a sample" button (no mic or STT key needed).
SAMPLE_NOTES = [
    "Sunita, 24 saal, 7 mahine garbhvati hai. BP 140/90 hai aur pairon mein sujan hai. "
    "Hb 9.5 aaya. Iron ki goli roz leni hai. Agle hafte PHC mein doctor ko dikhana hai.",
    "Rekha ke bete Aman ko teen din se bukhar hai, temperature 101 degree. ORS aur paracetamol diya. "
    "Kal phir se ghar jaakar dekhna hai.",
    "Meena, 5 mahine pregnant. Weight 52 kg, BP 110/70, sab theek hai. "
    "TT ka doosra injection agle mahine lagna hai.",
]

# Shown in History on a fresh install, newest first.
SEED_NOTES = [
    "Kavita, 8 mahine garbhvati. BP 150/100, sir dard aur chakkar aa rahe hain. "
    "Turant CHC refer kiya, kal subah ambulance se jaana hai.",
    "Pooja ki beti Anu, 9 mahine ki, weight 7.5 kg. Khasra ka teeka lag gaya. "
    "Agla teeka 6 hafte baad.",
    "Lakshmi, 22 saal, 3 mahine pregnant. Hb 11.2, BP 118/76. Calcium aur iron ki goli de di. "
    "Agle mahine ANC checkup ke liye bulaya.",
]

NUMBER_WORDS = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "che": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
_NUM = r"\b(\d+(?:\.\d+)?|" + "|".join(NUMBER_WORDS) + r")"

# Spoken medicine words -> how they appear in the record.
MEDICINES = {
    r"iron|ifa": "iron tablets", r"calcium": "calcium", r"folic": "folic acid", r"\bors\b": "ORS",
    r"paracetamol|crocin": "paracetamol", r"zinc": "zinc", r"\btt\b|tetanus": "TT injection",
    r"albendazole|keede ki goli": "deworming tablet",
}

# Warning signs an ASHA worker should escalate.
DANGER_SIGNS = {
    r"bleeding|khoon (aa|beh|gir)": "bleeding", r"sujan|swelling": "swelling",
    r"chakkar|dizz": "dizziness", r"sir ?dard|headache": "headache",
    r"bukhar|fever": "fever", r"saans|breath": "breathing trouble",
    r"dast|diarr": "diarrhoea", r"ulti|vomit": "vomiting", r"jhatke|fits|convuls": "fits",
}

FOLLOW_UP_WORDS = r"agle|agla|next|follow|phir se|dobara|baad|refer|kal\b|turant|bulaya|dikhana|checkup|check-up"

# Capitalised words at the start of a note that are not names.
NOT_NAMES = {
    "aaj", "today", "patient", "maine", "main", "mai", "ghar", "visit", "bp", "hb", "ek", "is",
    "the", "she", "he", "sab", "abhi", "kal", "agle", "naya", "nayi", "ye", "yeh", "unka", "unki",
}


def _number(word: str) -> float | None:
    word = word.lower()
    if word in NUMBER_WORDS:
        return NUMBER_WORDS[word]
    try:
        return float(word)
    except ValueError:
        return None


def _fmt(n: float) -> str:
    return str(int(n)) if n == int(n) else str(n)


def _sentences(text: str) -> list[str]:
    # A full stop between two digits is a decimal ("Hb 9.5"), not the end of a sentence.
    return [s.strip() for s in re.split(r"(?:\.(?!\d)|(?<!\d)\.|[!?\n;।])+", text) if s.strip()]


def _patient_name(text: str) -> str | None:
    if m := re.search(r"\b(?:naam|name(?: is)?|patient)\s*(?:hai|is|:|-)?\s*([A-Z][a-z]+)", text):
        return m.group(1)
    # "Rekha ke bete Aman ko bukhar hai": the patient is the child.
    if m := re.search(r"\b(?:ke|ki|ka) (?:bete|beti|beta|bachche|bachi|baby)\s+([A-Z][a-z]+)", text):
        return m.group(1)
    for word in re.findall(r"[A-Za-z]+", text)[:4]:
        if word[0].isupper() and not word.isupper() and word.lower() not in NOT_NAMES:
            return word
    return None


def _facts(text: str) -> tuple[list[str], list[str]]:
    """Clinical facts found in the note, and anything that looks wrong."""
    low = text.lower()
    facts, unclear = [], []

    if m := re.search(r"\b(?:bp|blood pressure)\D{0,12}(\d{2,3})\s*(?:/|by|bata|over)\s*(\d{2,3})", low):
        sys_, dia = int(m.group(1)), int(m.group(2))
        if not (60 <= sys_ <= 250 and 30 <= dia < sys_):
            unclear.append(f"BP {sys_}/{dia} looks unusual, check the numbers")
        high = sys_ >= 140 or dia >= 90
        facts.append(f"BP {sys_}/{dia}" + (" (high)" if high else ""))

    if m := re.search(r"\b(?:hb|hemoglobin|haemoglobin)\D{0,12}(\d{1,2}(?:\.\d)?)", low):
        hb = float(m.group(1))
        if not 3 <= hb <= 20:
            unclear.append(f"Hb {_fmt(hb)} looks unusual, check")
        facts.append(f"Hb {_fmt(hb)}" + (" (low)" if hb < 11 else ""))

    if re.search(r"garbh|pregnan", low) and (m := re.search(_NUM + r"\s*(?:mahine|mahina|months?)\b", low)):
        months = _number(m.group(1))
        if months is not None:
            if months > 10:
                unclear.append(f"{_fmt(months)} months pregnant is not possible, check")
            facts.append(f"{_fmt(months)} months pregnant")

    if m := re.search(r"(\d{1,3}(?:\.\d)?)\s*(?:kg|kilo)", low):
        facts.append(f"Weight {m.group(1)} kg")
    if m := re.search(r"(\d{2,3}(?:\.\d)?)\s*(?:degree|°|deg\b)", low):
        facts.append(f"Temperature {m.group(1)}°F")
    if m := re.search(r"\b(\d{1,3})\s*(?:saal|sal|years?|yrs?|varsh)\b", low):
        facts.append(f"Age {m.group(1)}")

    signs = [label for pattern, label in DANGER_SIGNS.items() if re.search(pattern, low)]
    if signs:
        facts.append("Warning signs: " + ", ".join(signs))
    medicines = [label for pattern, label in MEDICINES.items() if re.search(pattern, low)]
    if medicines:
        facts.append("Medicines: " + ", ".join(medicines))
    return facts, unclear


def parse(transcript: str) -> dict:
    """Rule-based stand-in for the LLM: same fields as SYSTEM_PROMPT in domain.py."""
    name = _patient_name(transcript)
    facts, unclear = _facts(transcript)
    sentences = _sentences(transcript)
    follow_up = next((s for s in sentences if re.search(FOLLOW_UP_WORDS, s, re.IGNORECASE)), None)
    if not facts and sentences:
        facts = [sentences[0][:160]]
    if name is None:
        unclear.append("Patient name not found in the note")
    return {"patient_name": name, "summary": facts, "follow_up": follow_up, "unclear": unclear}


def seed_if_empty() -> int:
    """Add the SEED_NOTES as entries when the database has none. Returns how many were added."""
    if db.list_entries(limit=1):
        return 0
    now = datetime.now(timezone.utc)
    for days_ago, note in enumerate(SEED_NOTES, start=1):
        when = (now - timedelta(days=days_ago, hours=3)).isoformat(timespec="seconds")
        db.save({
            "id": str(uuid.uuid4()),
            "transcript": note,
            "result": parse(note),
            "language": "hi",
            "recorded_at": when,
            "created_at": when,
            "meta": {"processed_by": "rules", "seed": True},
        })
    return len(SEED_NOTES)
