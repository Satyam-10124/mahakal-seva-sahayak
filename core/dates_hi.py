from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from core.config import get_settings

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Full Hindi number dictionary 0..100 (Devanagari + common Romanized Hinglish variants)
HINDI_NUMBERS: dict[str, int] = {
    "शून्य": 0, "जीरो": 0, "zero": 0,
    "एक": 1, "ek": 1, "one": 1,
    "दो": 2, "do": 2, "two": 2,
    "तीन": 3, "teen": 3, "tin": 3, "three": 3,
    "चार": 4, "chaar": 4, "char": 4, "four": 4,
    "पाँच": 5, "पांच": 5, "paanch": 5, "panch": 5, "five": 5,
    "छह": 6, "छः": 6, "छ": 6, "chhah": 6, "chhe": 6, "che": 6, "six": 6,
    "सात": 7, "saat": 7, "sat": 7, "seven": 7,
    "आठ": 8, "aath": 8, "ath": 8, "eight": 8,
    "नौ": 9, "nau": 9, "nine": 9,
    "दस": 10, "das": 10, "ten": 10,
    "ग्यारह": 11, "gyarah": 11, "eleven": 11,
    "बारह": 12, "barah": 12, "twelve": 12,
    "तेरह": 13, "terah": 13, "thirteen": 13,
    "चौदह": 14, "chaudah": 14, "fourteen": 14,
    "पंद्रह": 15, "पन्द्रह": 15, "pandrah": 15, "fifteen": 15,
    "सोलह": 16, "solah": 16, "sixteen": 16,
    "सत्रह": 17, "satrah": 17, "seventeen": 17,
    "अठारह": 18, "atharah": 18, "eighteen": 18,
    "उन्नीस": 19, "unnis": 19, "nineteen": 19,
    "बीस": 20, "bees": 20, "bis": 20, "twenty": 20,
    "इक्कीस": 21, "ikkis": 21,
    "बाईस": 22, "bais": 22,
    "तेईस": 23, "teis": 23,
    "चौबीस": 24, "chaubis": 24,
    "पच्चीस": 25, "pachis": 25, "pachchis": 25,
    "छब्बीस": 26, "chhabbis": 26,
    "सत्ताईस": 27, "sattais": 27,
    "अट्ठाईस": 28, "अठाईस": 28, "atthais": 28,
    "उनतीस": 29, "untis": 29,
    "तीस": 30, "tees": 30, "thirty": 30,
    "इकतीस": 31, "iktis": 31,
    "बत्तीस": 32, "battis": 32,
    "तैंतीस": 33, "taintis": 33,
    "चौंतीस": 34, "chauntis": 34,
    "पैंतीस": 35, "paintis": 35,
    "छत्तीस": 36, "chhattis": 36,
    "सैंतीस": 37, "saintis": 37,
    "अड़तीस": 38, "adtis": 38,
    "उनतालीस": 39, "untalis": 39,
    "चालीस": 40, "chalis": 40, "forty": 40,
    "इकतालीस": 41, "बयालीस": 42, "तैंतालीस": 43, "चवालीस": 44, "पैंतालीस": 45,
    "छियालीस": 46, "सैंतालीस": 47, "अड़तालीस": 48, "उनचास": 49,
    "पचास": 50, "pachas": 50, "fifty": 50,
    "इक्यावन": 51, "बावन": 52, "तिरपन": 53, "चौवन": 54, "पचपन": 55,
    "छप्पन": 56, "सत्तावन": 57, "अट्ठावन": 58, "उनसठ": 59,
    "साठ": 60, "saath": 60, "sixty": 60,
    "इकसठ": 61, "बासठ": 62, "तिरसठ": 63, "चौंसठ": 64, "पैंसठ": 65,
    "छियासठ": 66, "सड़सठ": 67, "अड़सठ": 68, "उनहत्तर": 69,
    "सत्तर": 70, "sattar": 70, "seventy": 70,
    "इकहत्तर": 71, "बहत्तर": 72, "तिहत्तर": 73, "चौहत्तर": 74, "पचहत्तर": 75,
    "छिहत्तर": 76, "सतहत्तर": 77, "अठहत्तर": 78, "उनासी": 79,
    "अस्सी": 80, "assi": 80, "eighty": 80,
    "इक्यासी": 81, "बयासी": 82, "तिरासी": 83, "चौरासी": 84, "पचासी": 85,
    "छियासी": 86, "सत्तासी": 87, "अट्ठासी": 88, "नवासी": 89,
    "नब्बे": 90, "nabbe": 90, "ninety": 90,
    "इक्यानवे": 91, "बानवे": 92, "तिरानवे": 93, "चौरानवे": 94, "पचानवे": 95,
    "छियानवे": 96, "सत्तानवे": 97, "अट्ठानवे": 98, "निन्यानवे": 99,
    "सौ": 100, "sau": 100, "hundred": 100,
}

MONTH_MAP: dict[str, int] = {
    "जनवरी": 1, "january": 1, "jan": 1,
    "फ़रवरी": 2, "फरवरी": 2, "february": 2, "feb": 2,
    "मार्च": 3, "march": 3, "mar": 3,
    "अप्रैल": 4, "april": 4, "apr": 4,
    "मई": 5, "may": 5,
    "जून": 6, "june": 6, "jun": 6,
    "जुलाई": 7, "july": 7, "jul": 7,
    "अगस्त": 8, "august": 8, "aug": 8,
    "सितंबर": 9, "सितम्बर": 9, "september": 9, "sep": 9, "sept": 9,
    "अक्टूबर": 10, "अक्तूबर": 10, "october": 10, "oct": 10,
    "नवंबर": 11, "नवम्बर": 11, "november": 11, "nov": 11,
    "दिसंबर": 12, "दिसम्बर": 12, "december": 12, "dec": 12,
}

HINDI_MONTH_NAMES = [
    "",
    "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
    "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर",
]

WEEKDAY_MAP: dict[str, int] = {
    "सोमवार": 0, "सोम": 0, "somwar": 0, "somvaar": 0, "monday": 0, "mon": 0,
    "मंगलवार": 1, "मंगल": 1, "mangalwar": 1, "mangalvaar": 1, "tuesday": 1, "tue": 1,
    "बुधवार": 2, "बुध": 2, "budhwar": 2, "budhvaar": 2, "wednesday": 2, "wed": 2,
    "गुरुवार": 3, "बृहस्पतिवार": 3, "वीरवार": 3, "guruwar": 3, "thursday": 3, "thu": 3,
    "शुक्रवार": 4, "शुक्र": 4, "shukrawar": 4, "shukravaar": 4, "friday": 4, "fri": 4,
    "शनिवार": 5, "शनि": 5, "shaniwar": 5, "shanivaar": 5, "saturday": 5, "sat": 5,
    "रविवार": 6, "इतवार": 6, "रवि": 6, "raviwar": 6, "ravivaar": 6, "itwar": 6, "sunday": 6, "sun": 6,
}

HINDI_WEEKDAY_NAMES = [
    "सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"
]


def today_ist() -> date:
    tz = ZoneInfo(get_settings().tz or "Asia/Kolkata")
    return datetime.now(tz).date()


def now_ist() -> datetime:
    tz = ZoneInfo(get_settings().tz or "Asia/Kolkata")
    return datetime.now(tz)


def normalize_devanagari_digits(text: str) -> str:
    return (text or "").translate(DEVANAGARI_DIGITS)


def parse_hindi_number(text: str) -> Optional[int]:
    """Extract an integer (0..100+) from Hindi words, Devanagari digits, or Arabic digits."""
    if not text:
        return None
    norm = normalize_devanagari_digits(text).strip().lower()

    # Exact token match first
    if norm in HINDI_NUMBERS:
        return HINDI_NUMBERS[norm]

    # Numeric digits
    m = re.search(r"\b(\d{1,3})\b", norm)
    if m:
        return int(m.group(1))

    # Word token search (longest match first to handle compound words)
    tokens = re.findall(r"[\u0900-\u097Fa-zA-Z]+", norm)
    for tok in tokens:
        if tok in HINDI_NUMBERS:
            return HINDI_NUMBERS[tok]

    return None


def _replace_hindi_number_words(text: str) -> str:
    tokens = re.split(r"(\s+)", text)
    out: list[str] = []
    for tok in tokens:
        clean = tok.strip(".,!?()").lower()
        if clean in HINDI_NUMBERS:
            out.append(str(HINDI_NUMBERS[clean]))
        else:
            out.append(tok)
    return "".join(out)


def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_hindi_date(raw: str, ref_date: Optional[date] = None) -> Optional[date]:
    """Parse Hindi, Hinglish, and English natural dates in Asia/Kolkata timezone.

    Supports:
    - ISO YYYY-MM-DD
    - DD/MM/YYYY, DD-MM-YYYY, DD/MM
    - आज, कल, परसों, नरसों, today, tomorrow, day after tomorrow
    - अगले सोमवार, इस शुक्रवार, next Monday, Monday
    - "20 तारीख", "बीस तारीख", "20 दिसंबर", "बीस दिसंबर", "20 Dec", "२० दिसंबर २०२६"
    """
    if not raw or not raw.strip():
        return None

    base = ref_date or today_ist()
    norm = normalize_devanagari_digits(raw).strip()
    low = norm.lower()

    # 1. Exact ISO YYYY-MM-DD
    m_iso = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", low)
    if m_iso:
        return _safe_date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))

    # 2. Numeric DD/MM/YYYY or DD-MM-YYYY or DD/MM
    m_dmy = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", low)
    if m_dmy:
        day_i = int(m_dmy.group(1))
        mon_i = int(m_dmy.group(2))
        yr_str = m_dmy.group(3)
        if yr_str:
            yr_i = int(yr_str)
            if yr_i < 100:
                yr_i += 2000
            return _safe_date(yr_i, mon_i, day_i)
        candidate = _safe_date(base.year, mon_i, day_i)
        if candidate and candidate < base:
            candidate = _safe_date(base.year + 1, mon_i, day_i)
        return candidate

    # 3. Relative days (check longer phrases first!)
    if any(p in low for p in ("day after tomorrow", "परसों", "परसो", "parson", "parso")):
        return base + timedelta(days=2)
    if any(p in low for p in ("नरसों", "नरसो", "narson", "narso")):
        return base + timedelta(days=3)
    if any(p in low for p in ("tomorrow", "कल", "kal")):
        return base + timedelta(days=1)
    if any(p in low for p in ("today", "आज", "aaj")):
        return base

    # 4. Weekday expressions ("अगले सोमवार", "next monday", "सोमवार")
    is_next = any(p in low for p in ("अगले", "अगला", "agle", "agla", "next", "आने वाले"))
    for w_name, target_wd in sorted(WEEKDAY_MAP.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"(?:^|[\s,]){re.escape(w_name)}(?:$|[\s,।])", low):
            days_ahead = (target_wd - base.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            elif is_next and days_ahead <= 2:
                # "next Monday" spoken on Saturday/Sunday usually refers to the coming Monday,
                # while if already same weekday or earlier in week it jumps +7.
                pass
            return base + timedelta(days=days_ahead)

    # 5. Convert Hindi number words ("बीस दिसंबर", "पंद्रह तारीख")
    converted = _replace_hindi_number_words(low)

    # 5a. Day + Month (+ optional Year), e.g., "20 दिसंबर", "20 dec 2026", "dec 20"
    for m_name, m_num in sorted(MONTH_MAP.items(), key=lambda kv: -len(kv[0])):
        if m_name in converted:
            # Pattern: "<day> <month> [year]"
            m1 = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{re.escape(m_name)}(?:\s+(\d{{4}}))?", converted)
            # Pattern: "<month> <day> [year]"
            m2 = re.search(rf"{re.escape(m_name)}\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,?\s*(\d{{4}}))?", converted)
            match = m1 or m2
            if match:
                day_i = int(match.group(1))
                yr_i = int(match.group(2)) if match.group(2) else base.year
                cand = _safe_date(yr_i, m_num, day_i)
                if cand and not match.group(2) and cand < base:
                    cand = _safe_date(base.year + 1, m_num, day_i)
                return cand

    # 5b. "<day> तारीख" / "<day> tarikh" / "<day> ko"
    m_tarikh = re.search(r"\b(\d{1,2})\s*(?:तारीख|तारीक|tarikh|tareekh|ko|को)\b", converted)
    if m_tarikh:
        day_i = int(m_tarikh.group(1))
        cand = _safe_date(base.year, base.month, day_i)
        if cand and cand >= base:
            return cand
        # Roll forward to next month
        next_m = base.month + 1
        next_y = base.year + (1 if next_m > 12 else 0)
        next_m = 1 if next_m > 12 else next_m
        return _safe_date(next_y, next_m, day_i)

    return None


def format_date_hi(d: date) -> str:
    """Format date naturally in Hindi for voice read-back, e.g., '20 दिसंबर 2026, रविवार'."""
    return f"{d.day} {HINDI_MONTH_NAMES[d.month]} {d.year}, {HINDI_WEEKDAY_NAMES[d.weekday()]}"


def compute_urgency_hi(target: date, ref_date: Optional[date] = None) -> str:
    """Classify urgency into आज / कल / बाद में."""
    base = ref_date or today_ist()
    diff = (target - base).days
    if diff <= 0:
        return "आज"
    if diff == 1:
        return "कल"
    return "बाद में"
