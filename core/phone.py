from __future__ import annotations

import re

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

HINDI_DIGIT_NAMES = {
    "0": "शून्य",
    "1": "एक",
    "2": "दो",
    "3": "तीन",
    "4": "चार",
    "5": "पाँच",
    "6": "छह",
    "7": "सात",
    "8": "आठ",
    "9": "नौ",
}


def normalize_indian_phone(raw: str) -> str:
    """Normalize any Indian phone input to 12-digit E.164 without '+': 91XXXXXXXXXX."""
    if not raw:
        return ""
    cleaned = raw.translate(DEVANAGARI_DIGITS)
    digits = re.sub(r"\D+", "", cleaned)
    if len(digits) == 10:
        return f"91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"91{digits[1:]}"
    if len(digits) == 12 and digits.startswith("91"):
        return digits
    if len(digits) > 10:
        return f"91{digits[-10:]}"
    return digits


def is_valid_indian_phone(raw: str) -> bool:
    norm = normalize_indian_phone(raw)
    return bool(re.fullmatch(r"91[6-9]\d{9}", norm))


def mask_phone(raw: str) -> str:
    """Mask phone number for privacy in logs (keep only last 4 digits)."""
    digits = re.sub(r"\D+", "", (raw or "").translate(DEVANAGARI_DIGITS))
    if len(digits) < 4:
        return "****"
    return f"{'*' * (len(digits) - 4)}{digits[-4:]}"


def format_phone_digit_by_digit(raw: str, hindi_words: bool = False) -> str:
    """Format 10-digit Indian mobile number digit-by-digit for voice read-back."""
    norm = normalize_indian_phone(raw)
    ten = norm[-10:] if len(norm) >= 10 else norm
    if hindi_words:
        return ", ".join(HINDI_DIGIT_NAMES.get(ch, ch) for ch in ten)
    return " ".join(ten)


def classify_local_or_outstation(city: str) -> str:
    """Return 'स्थानीय' if Ujjain, else 'बाहरी'."""
    c = (city or "").strip().lower()
    if any(tok in c for tok in ("ujjain", "उज्जैन", "उज्‍जैन", "mahakal")):
        return "स्थानीय"
    return "बाहरी"
