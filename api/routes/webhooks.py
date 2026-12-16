from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends

from api.auth import verify_internal_token
from core.config import get_settings
from core.logging import setup_logging
from core.models import CallEndPayload
from sheets.calls import get_call_log_service

logger = setup_logging("api.routes.webhooks")
router = APIRouter(prefix="/webhooks", tags=["webhooks"], dependencies=[Depends(verify_internal_token)])


async def _summarize_transcript_hi(transcript: str) -> str:
    """Summarize call transcript in 1 concise Hindi line using configured LLM or fallback."""
    clean = (transcript or "").strip()
    if not clean:
        return "कॉल समाप्त हुई (कोई ट्रांसक्रिप्ट उपलब्ध नहीं)।"

    settings = get_settings()
    prompt = (
        "नीचे भक्त और सेवा सहायक के बीच हुई कॉल का ट्रांसक्रिप्ट है। "
        "कृपया 1 छोटे हिंदी वाक्य (अधिकतम 25 शब्द) में सार लिखें (फ़ोन नंबर न लिखें):\n\n"
        f"{clean[:2500]}"
    )

    try:
        if settings.llm_provider == "GEMINI" and settings.gemini_api_key:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
            )
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.post(
                    url, json={"contents": [{"parts": [{"text": prompt}]}]}
                )
                if r.is_success:
                    cand = r.json().get("candidates", [{}])[0]
                    parts = cand.get("content", {}).get("parts", [{}])
                    txt = (parts[0].get("text") or "").strip()
                    if txt:
                        return txt
        elif settings.llm_provider == "SARVAM" and settings.sarvam_api_key:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.post(
                    "https://api.sarvam.ai/v1/chat/completions",
                    headers={"api-subscription-key": settings.sarvam_api_key},
                    json={
                        "model": settings.sarvam_llm_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 80,
                    },
                )
                if r.is_success:
                    txt = (
                        r.json()
                        .get("choices", [{}])[0]
                        .get("message", {})
                        .get("content", "")
                        .strip()
                    )
                    if txt:
                        return txt
        elif settings.llm_provider == "OPENAI" and settings.openai_api_key:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                    json={
                        "model": settings.openai_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 80,
                    },
                )
                if r.is_success:
                    txt = (
                        r.json()
                        .get("choices", [{}])[0]
                        .get("message", {})
                        .get("content", "")
                        .strip()
                    )
                    if txt:
                        return txt
    except Exception as exc:
        logger.warning("LLM summary fallback triggered: %s", exc)

    # Deterministic fallback summary (never blocks call logging)
    first_lines = " | ".join(line.strip() for line in clean.splitlines()[:2] if line.strip())
    return first_lines[:220] or "सेवा जानकारी / अनुरोध कॉल।"


@router.post("/call-end")
async def call_end_webhook(payload: CallEndPayload) -> dict:
    summary = payload.summary or await _summarize_transcript_hi(payload.transcript)
    record, synced = await get_call_log_service().log_call(payload, summary)
    return {
        "ok": True,
        "call_id": record.call_id,
        "estimated_cost_inr": record.estimated_cost_inr,
        "summary": record.summary,
        "synced_to_sheets": synced,
    }
