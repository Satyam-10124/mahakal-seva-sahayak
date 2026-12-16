"""Tests for P0 Human-Like Voice Engineering: TTS normalization, turn-taking, barge-in, fillers & KPIs."""
from __future__ import annotations

from agent.audio_cache import get_fixed_phrases
from agent.turn_control import (
    STT_KEYWORD_BOOST,
    CallTurnMetrics,
    detect_caller_register,
    is_real_interruption,
    is_turn_complete,
)
from core.tts_normalize_hi import format_phone_grouped_hi, int_to_hindi_words, tts_normalize_hi


def test_tts_normalize_times_dates_currency_phones_and_sevas():
    assert "सुबह चार बजे" in tts_normalize_hi("Bhasm Aarti 4:00 AM ko hoti hai")
    assert "भस्म आरती" in tts_normalize_hi("Bhasm Aarti 4:00 AM")
    assert "बीस दिसंबर" in tts_normalize_hi("Date 20/12 confirm karein")
    assert "बीस दिसंबर" in tts_normalize_hi("2026-12-20 ko seva")
    assert "दो सौ रुपये" in tts_normalize_hi("Dakshina ₹200 hai")
    assert "ग्यारह सौ रुपये" in tts_normalize_hi("Rs. 1,100")

    grouped = format_phone_grouped_hi("9826012345")
    assert grouped == "नौ-आठ-दो… छह-शून्य-एक… दो-तीन-चार-पाँच"
    assert "नौ-आठ-दो" in tts_normalize_hi("Phone 9826012345")


def test_tts_normalize_strips_banned_jargon():
    raw = "Your booking ID REQ-1217-ABCD request submitted to database without system error."
    clean = tts_normalize_hi(raw)
    for banned in ("booking id", "REQ-1217", "request submitted", "database", "system", "error"):
        assert banned.lower() not in clean.lower()


def test_barge_in_ignores_backchannels_and_noise():
    assert is_real_interruption("हाँ") is False
    assert is_real_interruption("हम्म जी") is False
    assert is_real_interruption("haan ji achha") is False
    assert is_real_interruption("hmm") is False
    assert is_real_interruption("") is False

    # Real barge-ins pass immediately
    assert is_real_interruption("रुको") is True
    assert is_real_interruption("नहीं") is True
    assert is_real_interruption("भस्म आरती नहीं श्रृंगार चाहिए") is True
    assert is_real_interruption("चार लोग होंगे") is True


def test_semantic_turn_completeness():
    # Incomplete Hindi pauses -> wait
    assert is_turn_complete("मैं 20 तारीख को") is False
    assert is_turn_complete("मैं 20 तारीख को…") is False
    assert is_turn_complete("भस्म आरती के लिए") is False
    assert is_turn_complete("मेरा नाम") is False

    # Complete utterances -> respond immediately
    assert is_turn_complete("इंदौर") is True
    assert is_turn_complete("परसों") is True
    assert is_turn_complete("हाँ सही है") is True
    assert is_turn_complete("भस्म आरती का समय क्या है") is True


def test_caller_register_mirroring_and_metrics():
    assert detect_caller_register("भस्म आरती कब होती है") == "hi_pure"
    assert detect_caller_register("Bhasm aarti kab hoti hai ji") == "hinglish"
    assert detect_caller_register("What time is morning aarti") == "en"

    m = CallTurnMetrics()
    for ms in (420, 510, 620, 740, 1100):
        m.record_turn_latency(ms)
    assert m.p50_ms == 620.0
    assert m.p90_ms == 1100.0
    assert m.p50_ms < 800
    assert m.p90_ms < 1300

    # Verify Gauri persona & pre-cached phrases + STT keyword boost
    phrases = get_fixed_phrases()
    assert "गौरी" in phrases["greeting"]
    assert "लिख रही हूँ" in phrases["filler_write"]
    assert "भस्म आरती" in STT_KEYWORD_BOOST
    assert int_to_hindi_words(250) == "दो सौ पचास"
