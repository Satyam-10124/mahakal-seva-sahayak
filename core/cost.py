from __future__ import annotations

import math
from dataclasses import dataclass

from core.config import get_settings


@dataclass(frozen=True)
class CallCostBreakdown:
    duration_sec: float
    billable_minutes: float
    telephony_inr: float
    stt_inr: float
    tts_inr: float
    llm_inr: float
    total_inr: float
    rate_per_min_inr: float


def calculate_call_cost(duration_sec: float) -> CallCostBreakdown:
    """Estimate all-in INR call cost using env-configured per-minute rates.

    Target <= INR 3.00/min (default env: 0.8 + 0.5 + 0.4 + 0.1 = INR 1.80/min).
    """
    settings = get_settings()
    safe_sec = max(0.0, float(duration_sec))
    minutes = safe_sec / 60.0 if safe_sec > 0 else 0.0
    # Use fractional minutes for exact accounting with 0.01 precision
    telephony = minutes * settings.telephony_rate
    stt = minutes * settings.stt_rate
    tts = minutes * settings.tts_rate
    llm = minutes * settings.llm_rate
    rate_per_min = (
        settings.telephony_rate
        + settings.stt_rate
        + settings.tts_rate
        + settings.llm_rate
    )
    total = telephony + stt + tts + llm

    return CallCostBreakdown(
        duration_sec=safe_sec,
        billable_minutes=round(minutes, 3),
        telephony_inr=round(telephony, 2),
        stt_inr=round(stt, 2),
        tts_inr=round(tts, 2),
        llm_inr=round(llm, 2),
        total_inr=round(total, 2),
        rate_per_min_inr=round(rate_per_min, 2),
    )


def format_duration_mmss(duration_sec: float) -> str:
    sec = max(0, int(math.ceil(duration_sec)))
    return f"{sec // 60}m {sec % 60:02d}s"
