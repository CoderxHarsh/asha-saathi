"""Run every clip in samples/ through each STT provider that has a key, side by side.

Usage:
    uv run python -m scripts.test_clips              # all providers with a key set
    uv run python -m scripts.test_clips hi           # force a language
    uv run python -m scripts.test_clips "" groq      # only some providers

Compare the lines by ear: which one wrote what was actually said?
Lines marked "check:" are phrases Whisper itself was unsure about.
"""

import os
import sys
from pathlib import Path

from app import domain, stt
from app.errors import STTError

AUDIO_EXT = {".wav", ".mp3", ".m4a", ".webm", ".ogg", ".flac", ".mp4"}
SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def main() -> None:
    language = (sys.argv[1] if len(sys.argv) > 1 else "") or domain.DEFAULT_LANGUAGE
    wanted = sys.argv[2:] or list(stt.PROVIDERS)
    providers = [p for p in wanted if os.getenv(stt.API_KEYS.get(p, ""))]
    skipped = [p for p in wanted if p not in providers]
    if skipped:
        print(f"Skipping (no API key): {', '.join(skipped)}\n")
    if not providers:
        print("No provider has an API key set.")
        return

    clips = sorted(p for p in SAMPLES.iterdir() if p.suffix.lower() in AUDIO_EXT)
    if not clips:
        print(f"No audio files in {SAMPLES}. Record a few clips and drop them there.")
        return

    os.environ["STT_FALLBACK"] = ""  # compare each provider on its own, no fallback
    totals = {p: [] for p in providers}
    for clip in clips:
        print(f"== {clip.name} ({clip.stat().st_size // 1024} KB)")
        for name in providers:
            os.environ["STT_PROVIDER"] = name
            try:
                r = stt.transcribe(clip.read_bytes(), filename=clip.name, language=language, prompt=domain.STT_PROMPT)
            except STTError as e:
                print(f"  {name:7} FAILED: {e}")
                continue
            totals[name].append(r.latency_ms)
            print(f"  {name:7} {r.latency_ms:5} ms [{r.language}] {r.text}")
            for phrase in r.low_confidence:
                print(f"          check: {phrase}")
        print()

    for name, times in totals.items():
        if times:
            print(f"{name}: average {sum(times) // len(times)} ms over {len(times)} clips")


if __name__ == "__main__":
    main()
