"""Human-like turn-taking, smart barge-in filtering, STT keyword boost, and per-turn KPI telemetry."""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field

# Backchannels & short filler acknowledgements that should NOT interrupt Gauri mid-sentence
BACKCHANNEL_TOKENS: set[str] = {
    "हाँ", "हां", "जी", "हाँजी", "हम्म", "हूँ", "हूं", "अच्छा", "ठीक", "ओके",
    "haan", "han", "ha", "ji", "haanji", "hmm", "hmmm", "hm", "uh", "uhh",
    "achha", "accha", "acchha", "ok", "okay", "right", "yes", "yeah", "mm",
}

# Trailing Hindi/Hinglish words indicating the speaker paused mid-sentence (not finished!)
INCOMPLETE_TRAILING_WORDS: set[str] = {
    "को", "के", "की", "का", "में", "पर", "से", "और", "या", "तो", "कि", "क्योंकि",
    "लेकिन", "मगर", "अगर", "यदि", "जब", "जैसे", "लिए", "मेरा", "हमारा", "मैं", "हम",
    "ko", "ke", "ki", "ka", "mein", "me", "par", "se", "aur", "ya", "toh", "to",
    "kyunki", "lekin", "agar", "mera", "main", "hum", "and", "or", "for", "on", "at",
}

# Domain vocabulary for Sarvam STT keyword boosting
STT_KEYWORD_BOOST: list[str] = [
    "भस्म आरती", "Bhasm Aarti",
    "श्रृंगार आरती", "Shringar",
    "शयन आरती", "Shayan Aarti",
    "संध्या आरती", "Sandhya Aarti",
    "महाकाल", "महाकालेश्वर", "Mahakal",
    "उज्जैन", "Ujjain",
    "अभिषेक", "रुद्राभिषेक", "Abhishek", "Rudrabhishek",
    "कालसर्प", "महामृत्युंजय",
    "शीघ्र दर्शन", "नंदी हॉल", "गर्भगृह",
    "पंडित जी", "गौरी",
]


def _clean_words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[\u0900-\u097Fa-zA-Z0-9]+", text or "")]


def is_real_interruption(transcript: str, min_words: int = 2) -> bool:
    """Return True only if caller spoke >= min_words of meaningful content (ignores coughs, bells, 'haan/hmm/ji')."""
    words = _clean_words(transcript)
    if not words:
        return False

    # Ignore pure backchannels ("haan", "haan ji", "hmm achha")
    meaningful = [w for w in words if w not in BACKCHANNEL_TOKENS]
    if not meaningful:
        return False

    # Allow explicit 1-word stop/correction commands ("रुको", "रुकिए", "नहीं", "stop", "wait")
    if len(words) == 1 and words[0] in {"रुको", "रुकिए", "नहीं", "नही", "गलत", "stop", "wait", "no"}:
        return True

    return len(words) >= min_words


def is_turn_complete(transcript: str) -> bool:
    """Heuristic semantic end-of-turn check (complements Pipecat Smart Turn / Silero VAD).

    Returns False if the caller paused mid-phrase like "मैं 20 तारीख को…" or "मेरा नाम…".
    """
    raw = (transcript or "").strip()
    if not raw:
        return False
    if raw.endswith(("…", "...")):
        return False

    words = _clean_words(raw)
    if not words:
        return False

    # Single meaningful word like "हाँ", "इंदौर", "परसों", "3", "धन्यवाद" IS complete
    if len(words) == 1:
        return words[0] not in INCOMPLETE_TRAILING_WORDS

    last_word = words[-1]
    if last_word in INCOMPLETE_TRAILING_WORDS:
        return False

    # Incomplete trailing phrase patterns ("20 तारीख को", "भस्म आरती के लिए", "मेरा नाम")
    if len(words) >= 2 and f"{words[-2]} {words[-1]}" in {
        "के लिए", "ke liye", "तारीख को", "tarikh ko",
        "मेरा नाम", "mera naam", "मेरा नंबर", "mera number", "मेरा फ़ोन",
    }:
        return False

    return True


def detect_caller_register(transcript: str) -> str:
    """Detect caller language register so Gauri can mirror them: 'hi_pure' | 'hinglish' | 'en'."""
    if not transcript:
        return "hi_pure"
    devanagari = len(re.findall(r"[\u0900-\u097F]", transcript))
    latin = len(re.findall(r"[a-zA-Z]", transcript))
    if devanagari > 0 and latin == 0:
        return "hi_pure"
    if latin > 0 and devanagari == 0:
        # Distinguish Hinglish ("kab hoti hai") vs English ("what time is bhasm aarti")
        hinglish_markers = {"hai", "hain", "kab", "kya", "ji", "kal", "parson", "karna", "chahiye", "mera", "naam", "kitne"}
        words = set(_clean_words(transcript))
        if words & hinglish_markers:
            return "hinglish"
        return "en"
    return "hinglish"


@dataclass
class CallTurnMetrics:
    """Per-call human-like voice quality telemetry (Section 7 P0 targets)."""

    turn_latencies_ms: list[float] = field(default_factory=list)
    interruptions: int = 0
    false_interruptions_ignored: int = 0
    repeats: int = 0
    mid_call_hangup: bool = False

    def record_turn_latency(self, ms: float) -> None:
        if ms >= 0:
            self.turn_latencies_ms.append(round(ms, 1))

    @property
    def p50_ms(self) -> float | None:
        if not self.turn_latencies_ms:
            return None
        return round(statistics.median(self.turn_latencies_ms), 1)

    @property
    def p90_ms(self) -> float | None:
        if not self.turn_latencies_ms:
            return None
        ordered = sorted(self.turn_latencies_ms)
        idx = max(0, min(len(ordered) - 1, int(len(ordered) * 0.9 + 0.999) - 1))
        return round(ordered[idx], 1)

    def to_dict(self) -> dict:
        return {
            "turns": len(self.turn_latencies_ms),
            "latency_p50_ms": self.p50_ms,
            "latency_p90_ms": self.p90_ms,
            "interruptions": self.interruptions,
            "false_interruptions_ignored": self.false_interruptions_ignored,
            "repeats": self.repeats,
            "mid_call_hangup": self.mid_call_hangup,
        }
