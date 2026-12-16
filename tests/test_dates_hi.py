from __future__ import annotations

from datetime import date

import pytest

from core.dates_hi import (
    compute_urgency_hi,
    format_date_hi,
    normalize_devanagari_digits,
    parse_hindi_date,
    parse_hindi_number,
)

REF = date(2026, 12, 17)  # Thursday


def test_relative_dates():
    assert parse_hindi_date("आज", ref_date=REF) == date(2026, 12, 17)
    assert parse_hindi_date("today", ref_date=REF) == date(2026, 12, 17)
    assert parse_hindi_date("कल", ref_date=REF) == date(2026, 12, 18)
    assert parse_hindi_date("tomorrow", ref_date=REF) == date(2026, 12, 18)
    assert parse_hindi_date("परसों", ref_date=REF) == date(2026, 12, 19)
    assert parse_hindi_date("day after tomorrow", ref_date=REF) == date(2026, 12, 19)
    assert parse_hindi_date("नरसों", ref_date=REF) == date(2026, 12, 20)


def test_weekdays():
    # REF is Thu 2026-12-17 -> next Monday is 2026-12-21
    assert parse_hindi_date("अगले सोमवार", ref_date=REF) == date(2026, 12, 21)
    assert parse_hindi_date("next Monday", ref_date=REF) == date(2026, 12, 21)
    assert parse_hindi_date("रविवार", ref_date=REF) == date(2026, 12, 20)
    # Same weekday jumps +7 days
    assert parse_hindi_date("गुरुवार", ref_date=REF) == date(2026, 12, 24)


def test_day_month_and_tarikh():
    assert parse_hindi_date("20 तारीख", ref_date=REF) == date(2026, 12, 20)
    assert parse_hindi_date("बीस तारीख", ref_date=REF) == date(2026, 12, 20)
    assert parse_hindi_date("बीस दिसंबर", ref_date=REF) == date(2026, 12, 20)
    assert parse_hindi_date("२० दिसंबर", ref_date=REF) == date(2026, 12, 20)
    assert parse_hindi_date("25 Dec", ref_date=REF) == date(2026, 12, 25)
    assert parse_hindi_date("2026-12-22", ref_date=REF) == date(2026, 12, 22)
    assert parse_hindi_date("22/12/2026", ref_date=REF) == date(2026, 12, 22)
    # Past date in current month rolls to next month/year
    assert parse_hindi_date("5 तारीख", ref_date=REF) == date(2027, 1, 5)
    assert parse_hindi_date("10 जनवरी", ref_date=REF) == date(2027, 1, 10)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("एक", 1),
        ("दो", 2),
        ("तीन", 3),
        ("पाँच", 5),
        ("दस", 10),
        ("पंद्रह", 15),
        ("बीस", 20),
        ("पच्चीस", 25),
        ("पचास", 50),
        ("सौ", 100),
        ("३ व्यक्ति", 3),
        ("१२", 12),
        ("four", 4),
    ],
)
def test_hindi_numbers(text: str, expected: int):
    assert parse_hindi_number(text) == expected


def test_devanagari_and_formatting():
    assert normalize_devanagari_digits("९८२६०१२३४५") == "9826012345"
    assert "दिसंबर" in format_date_hi(date(2026, 12, 20))
    assert compute_urgency_hi(REF, ref_date=REF) == "आज"
    assert compute_urgency_hi(date(2026, 12, 18), ref_date=REF) == "कल"
    assert compute_urgency_hi(date(2026, 12, 25), ref_date=REF) == "बाद में"
