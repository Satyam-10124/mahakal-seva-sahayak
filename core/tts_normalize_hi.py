"""Hindi TTS text normalization & banned-word sanitizer (P0 Human-Like Voice).

Converts raw written/structured text into natural spoken Hindi before streaming to Sarvam Bulbul TTS:
- Times:    "4:00 AM" -> "सुबह चार बजे", "7:30 PM" -> "शाम साढ़े सात बजे"
- Dates:    "20/12" / "2026-12-20" -> "बीस दिसंबर"
- Currency: "₹200" / "Rs. 250" -> "दो सौ रुपये" / "दो सौ पचास रुपये"
- Phones:   "9826012345" -> "नौ-आठ-दो… छह-शून्य-एक… दो-तीन-चार-पाँच"
- English seva names -> crisp Hindi pronunciation
- Strips robotic jargon & banned technical words (system, booking ID, database, error, etc.)
"""
from __future__ import annotations

import re

from core.dates_hi import HINDI_MONTH_NAMES

_NUM_WORDS_0_100: dict[int, str] = {
    0: "शून्य", 1: "एक", 2: "दो", 3: "तीन", 4: "चार", 5: "पाँच",
    6: "छह", 7: "सात", 8: "आठ", 9: "नौ", 10: "दस",
    11: "ग्यारह", 12: "बारह", 13: "तेरह", 14: "चौदह", 15: "पंद्रह",
    16: "सोलह", 17: "सत्रह", 18: "अठारह", 19: "उन्नीस", 20: "बीस",
    21: "इक्कीस", 22: "बाईस", 23: "तेईस", 24: "चौबीस", 25: "पच्चीस",
    26: "छब्बीस", 27: "सत्ताईस", 28: "अट्ठाईस", 29: "उनतीस", 30: "तीस",
    31: "इकतीस", 32: "बत्तीस", 33: "तैंतीस", 34: "चौंतीस", 35: "पैंतीस",
    36: "छत्तीस", 37: "सैंतीस", 38: "अड़तीस", 39: "उनतालीस", 40: "चालीस",
    41: "इकतालीस", 42: "बयालीस", 43: "तैंतालीस", 44: "चवालीस", 45: "पैंतालीस",
    46: "छियालीस", 47: "सैंतालीस", 48: "अड़तालीस", 49: "उनचास", 50: "पचास",
    51: "इक्यावन", 52: "बावन", 53: "तिरपन", 54: "चौवन", 55: "पचपन",
    56: "छप्पन", 57: "सत्तावन", 58: "अट्ठावन", 59: "उनसठ", 60: "साठ",
    61: "इकसठ", 62: "बासठ", 63: "तिरसठ", 64: "चौंसठ", 65: "पैंसठ",
    66: "छियासठ", 67: "सड़सठ", 68: "अड़सठ", 69: "उनहत्तर", 70: "सत्तर",
    71: "इकहत्तर", 72: "बहत्तर", 73: "तिहत्तर", 74: "चौहत्तर", 75: "पचहत्तर",
    76: "छिहत्तर", 77: "सतहत्तर", 78: "अठहत्तर", 79: "उनासी", 80: "अस्सी",
    81: "इक्यासी", 82: "बयासी", 83: "तिरासी", 84: "चौरासी", 85: "पचासी",
    86: "छियासी", 87: "सत्तासी", 88: "अट्ठासी", 89: "नवासी", 90: "नब्बे",
    91: "इक्यानवे", 92: "बानवे", 93: "तिरानवे", 94: "चौरानवे", 95: "पचानवे",
    96: "छियानवे", 97: "सत्तानवे", 98: "अट्ठानवे", 99: "निन्यानवे", 100: "सौ",
}

_DIGIT_WORD = {str(k): _NUM_WORDS_0_100[k] for k in range(10)}

# English seva & temple terms -> Hindi phonetic pronunciation
_SEVA_PRONUNCIATION_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bbhasma?\s*aarti\b", re.I), "भस्म आरती"),
    (re.compile(r"\bshringaa?r(\s*aarti)?\b", re.I), "श्रृंगार आरती"),
    (re.compile(r"\bshayan\s*aarti\b", re.I), "शयन आरती"),
    (re.compile(r"\bsandhya\s*aarti\b", re.I), "संध्या आरती"),
    (re.compile(r"\bshighra\s*darshan\b", re.I), "शीघ्र दर्शन"),
    (re.compile(r"\bdarshan\b", re.I), "दर्शन"),
    (re.compile(r"\brudrabhishek\b", re.I), "रुद्राभिषेक"),
    (re.compile(r"\babhishek\b", re.I), "अभिषेक"),
    (re.compile(r"\bkaal\s*sarp\b", re.I), "कालसर्प"),
    (re.compile(r"\bmahakaleshwar\b", re.I), "महाकालेश्वर"),
    (re.compile(r"\bmahakal\b", re.I), "महाकाल"),
    (re.compile(r"\bujjain\b", re.I), "उज्जैन"),
    (re.compile(r"\bwhatsapp\b", re.I), "व्हाट्सऐप"),
    (re.compile(r"\baadhaar?\b", re.I), "आधार"),
    (re.compile(r"\bpandit\s*ji\b", re.I), "पंडित जी"),
]

# Banned robotic words -> natural spoken Hindi replacements
BANNED_WORD_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bbooking\s*id\b", re.I), "आपका नाम"),
    (re.compile(r"\brequest\s*id\b", re.I), "आपका नाम"),
    (re.compile(r"\brequest\s*submitted\b", re.I), "आपका नाम लिख लिया है"),
    (re.compile(r"\bdatabase\b", re.I), "कार्यालय की सूची"),
    (re.compile(r"\bsystem\s*down\b", re.I), "अभी थोड़ी दिक्कत है"),
    (re.compile(r"\bsystem\b", re.I), "कार्यालय"),
    (re.compile(r"\bserver\b", re.I), "कार्यालय"),
    (re.compile(r"\bprocess\b", re.I), "तरीका"),
    (re.compile(r"\bdetails\b", re.I), "जानकारी"),
    (re.compile(r"\berror\b", re.I), "थोड़ी दिक्कत"),
    (re.compile(r"विवरण\s*प्रदान\s*करें", re.I), "जानकारी बता दीजिए"),
    (re.compile(r"\((?:REQ|CB|SIM|CALL)-[A-Z0-9-]+\)"), ""),
    (re.compile(r"\b(?:REQ|CB|SIM|CALL)-[A-Z0-9-]+\b"), ""),
]


def int_to_hindi_words(n: int) -> str:
    """Convert non-negative integer (up to 99,999) into natural spoken Hindi words."""
    if n < 0:
        return str(n)
    if n <= 100:
        return _NUM_WORDS_0_100[n]
    parts: list[str] = []
    if n >= 1000:
        thousands = n // 1000
        rem = n % 1000
        # Special natural Hindi phrasing: 1100 -> ग्यारह सौ, 1200 -> बारह सौ, 1500 -> पंद्रह सौ
        if rem in (0, 100, 200, 500) and 1100 <= n <= 1900 and n % 100 == 0:
            return f"{_NUM_WORDS_0_100[n // 100]} सौ"
        parts.append(f"{int_to_hindi_words(thousands)} हज़ार")
        n = rem
    if n >= 100:
        hundreds = n // 100
        n = n % 100
        parts.append(f"{_NUM_WORDS_0_100[hundreds]} सौ")
    if n > 0:
        parts.append(_NUM_WORDS_0_100[n])
    return " ".join(parts)


def format_phone_grouped_hi(raw_phone: str) -> str:
    """Format 10-digit Indian phone in human spoken groups: 'नौ-आठ-दो… छह-शून्य-एक… दो-तीन-चार-पाँच'."""
    digits = re.sub(r"\D+", "", raw_phone)
    if len(digits) > 10:
        digits = digits[-10:]
    if len(digits) != 10:
        return "-".join(_DIGIT_WORD.get(d, d) for d in digits)

    g1 = "-".join(_DIGIT_WORD[d] for d in digits[0:3])
    g2 = "-".join(_DIGIT_WORD[d] for d in digits[3:6])
    g3 = "-".join(_DIGIT_WORD[d] for d in digits[6:10])
    return f"{g1}… {g2}… {g3}"


def _period_for_hour(hour_24: int) -> str:
    if 4 <= hour_24 < 12:
        return "सुबह"
    if 12 <= hour_24 < 16:
        return "दोपहर"
    if 16 <= hour_24 < 20:
        return "शाम"
    return "रात"


def _speak_time(hour_24: int, minute: int, explicit_period: str = "") -> str:
    period = explicit_period or _period_for_hour(hour_24)
    h12 = hour_24 % 12 or 12
    h_word = _NUM_WORDS_0_100[h12]

    if minute == 0:
        return f"{period} {h_word} बजे"
    if minute == 30:
        if h12 == 1:
            return f"{period} डेढ़ बजे"
        if h12 == 2:
            return f"{period} ढाई बजे"
        return f"{period} साढ़े {h_word} बजे"
    if minute == 15:
        return f"{period} सवा {h_word} बजे"
    if minute == 45:
        next_h = (h12 % 12) + 1
        return f"{period} पौने {_NUM_WORDS_0_100[next_h]} बजे"
    return f"{period} {h_word} बजकर {_NUM_WORDS_0_100[minute]} मिनट"


def _replace_times(text: str) -> str:
    # 1. Explicit AM/PM: "4:00 AM", "07:30 pm"
    def _am_pm(m: re.Match[str]) -> str:
        h = int(m.group(1))
        mi = int(m.group(2))
        mer = m.group(3).upper()
        if mer == "PM" and h < 12:
            h += 12
        elif mer == "AM" and h == 12:
            h = 0
        return _speak_time(h, mi)

    text = re.sub(r"\b(\d{1,2}):(\d{2})\s*(AM|PM)\b", _am_pm, text, flags=re.I)

    # 2. Hindi context times: "सुबह 4:00 बजे", "रात्रि 10:30 बजे", "शाम 7:00"
    def _hi_time(m: re.Match[str]) -> str:
        prefix = m.group(1) or ""
        h = int(m.group(2))
        mi = int(m.group(3))
        period_map = {
            "सुबह": "सुबह", "प्रातः": "सुबह",
            "दोपहर": "दोपहर",
            "शाम": "शाम", "संध्या": "शाम",
            "रात": "रात", "रात्रि": "रात",
        }
        p = period_map.get(prefix.strip(), "")
        return _speak_time(h, mi, explicit_period=p)

    text = re.sub(
        r"(?:(सुबह|प्रातः|दोपहर|शाम|संध्या|रात|रात्रि)\s+)?\b(\d{1,2}):(\d{2})\s*(?:बजे)?",
        _hi_time,
        text,
    )
    return text


def _replace_dates(text: str) -> str:
    # ISO YYYY-MM-DD -> "बीस दिसंबर"
    def _iso(m: re.Match[str]) -> str:
        mon = int(m.group(2))
        day = int(m.group(3))
        if 1 <= mon <= 12 and 1 <= day <= 31:
            return f"{_NUM_WORDS_0_100[day]} {HINDI_MONTH_NAMES[mon]}"
        return m.group(0)

    text = re.sub(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", _iso, text)

    # DD/MM or DD/MM/YYYY -> "बीस दिसंबर"
    def _dmy(m: re.Match[str]) -> str:
        day = int(m.group(1))
        mon = int(m.group(2))
        if 1 <= mon <= 12 and 1 <= day <= 31:
            return f"{_NUM_WORDS_0_100[day]} {HINDI_MONTH_NAMES[mon]}"
        return m.group(0)

    text = re.sub(r"\b(\d{1,2})/(\d{1,2})(?:/\d{2,4})?\b", _dmy, text)
    return text


def _replace_currency(text: str) -> str:
    def _cur(m: re.Match[str]) -> str:
        raw_num = m.group(1).replace(",", "")
        if raw_num.isdigit():
            return f"{int_to_hindi_words(int(raw_num))} रुपये"
        return m.group(0)

    text = re.sub(r"(?:₹|Rs\.?\s*|INR\s*)([\d,]+)", _cur, text, flags=re.I)
    return text


def _replace_phones(text: str) -> str:
    # Match spaced digit-by-digit ("9 8 2 6 0 1 2 3 4 5") or raw Indian mobile ("+91 9826012345")
    text = re.sub(
        r"(?<!\d)(?:\+?91[\s-]?)?([6-9](?:[\s-]?\d){9})(?!\d)",
        lambda m: format_phone_grouped_hi(m.group(1)),
        text,
    )
    return text


def tts_normalize_hi(text: str) -> str:
    """Normalize text for natural spoken Hindi TTS output (Sarvam Bulbul)."""
    if not text:
        return ""

    out = text
    # Remove markdown & decorative symbols that cause TTS hiccups
    out = re.sub(r"[*_`#🙏🕉️📞📅👤📌📝⏱️]+", " ", out)
    out = out.replace("|", "। ").replace("—", ", ")

    # Apply banned-word replacements first
    for pat, repl in BANNED_WORD_REPLACEMENTS:
        out = pat.sub(repl, out)

    # Normalize currency, dates, phones, times, and English seva names
    out = _replace_currency(out)
    out = _replace_dates(out)
    out = _replace_phones(out)
    out = _replace_times(out)

    for pat, repl in _SEVA_PRONUNCIATION_MAP:
        out = pat.sub(repl, out)

    # Clean whitespace & punctuation
    out = re.sub(r"\s{2,}", " ", out).strip()
    out = re.sub(r"\s+([।,?.!])", r"\1", out)
    return out
