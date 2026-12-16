from __future__ import annotations

import statistics

from fastapi import APIRouter, Depends, HTTPException

from api.auth import verify_internal_token
from core.config import get_settings
from core.dates_hi import today_ist
from core.queue_db import get_queue_db
from scheduler.jobs import flush_write_queue_job, run_daily_summary_job
from sheets.catalog import get_catalog_service
from sheets.client import TAB_CALL_LOGS, TAB_CALLBACKS, TAB_REQUESTS, get_sheets_client

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/health")
async def health() -> dict:
    settings = get_settings()
    sheets = get_sheets_client()
    db = get_queue_db()
    pending_q = await db.pending_queue_count()
    return {
        "ok": True,
        "service": "mahakal-seva-sahayak",
        "llm_provider": settings.llm_provider,
        "notify_channel": settings.notify_channel,
        "sheets_configured": sheets.is_configured(),
        "pending_queue_items": pending_q,
        "demo_mode": settings.is_demo,
        "tz": settings.tz,
    }


@router.get("/stats")
async def stats() -> dict:
    db = get_queue_db()
    requests_list = await db.get_all_requests()
    callbacks_list = await db.get_all_callbacks()
    calls_list = await db.get_all_calls()
    today_iso = today_ist().isoformat()

    by_status: dict[str, int] = {}
    by_seva: dict[str, int] = {}
    for r in requests_list:
        st = r.get("status", "लंबित")
        sv = r.get("seva_name", "अन्य")
        by_status[st] = by_status.get(st, 0) + 1
        by_seva[sv] = by_seva.get(sv, 0) + 1

    latencies = [c["latency_ms"] for c in calls_list if isinstance(c.get("latency_ms"), (int, float))]
    p50_ms = round(statistics.median(latencies), 1) if latencies else None
    p90_ms = (
        round(sorted(latencies)[max(0, int(len(latencies) * 0.9 + 0.999) - 1)], 1) if latencies else None
    )
    total_calls = len(calls_list)
    total_interruptions = sum(int(c.get("interruptions", 0)) for c in calls_list)
    total_repeats = sum(int(c.get("repeats", 0)) for c in calls_list)
    mid_hangups = sum(1 for c in calls_list if c.get("mid_call_hangup"))
    repeat_rate_pct = round((total_repeats / total_calls) * 100, 1) if total_calls else 0.0
    mid_hangup_rate_pct = round((mid_hangups / total_calls) * 100, 1) if total_calls else 0.0
    total_cost = round(sum(float(c.get("estimated_cost_inr", 0.0)) for c in calls_list), 2)

    settings = get_settings()
    return {
        "ok": True,
        "date": today_iso,
        "s2s_mode": settings.s2s_mode,
        "persona": settings.agent_persona_name,
        "calls_total": total_calls,
        "calls_today": sum(1 for c in calls_list if str(c.get("started_at", "")).startswith(today_iso)),
        "requests_total": len(requests_list),
        "requests_by_status": by_status,
        "requests_by_seva": by_seva,
        "callbacks_pending": sum(1 for c in callbacks_list if c.get("status") == "लंबित"),
        "pending_queue_items": await db.pending_queue_count(),
        "total_estimated_cost_inr": total_cost,
        "human_quality_kpis": {
            "latency_p50_ms": p50_ms,
            "target_p50_ms": 800,
            "latency_p90_ms": p90_ms,
            "target_p90_ms": 1300,
            "interruptions_total": total_interruptions,
            "repeat_rate_pct": repeat_rate_pct,
            "target_repeat_rate_pct": 10.0,
            "mid_call_hangup_rate_pct": mid_hangup_rate_pct,
            "target_mid_hangup_rate_pct": 5.0,
        },
    }


@router.post("/demo-reset", dependencies=[Depends(verify_internal_token)])
async def demo_reset() -> dict:
    settings = get_settings()
    if not settings.is_demo:
        raise HTTPException(status_code=403, detail="demo-reset is only allowed when DEMO=1")

    db = get_queue_db()
    await db.clear_demo_data()

    sheets = get_sheets_client()
    sheets_cleared = False
    if sheets.is_configured():
        for tab in (TAB_REQUESTS, TAB_CALLBACKS, TAB_CALL_LOGS):
            await sheets.clear_data_rows(tab)
        sheets_cleared = True

    return {"ok": True, "sqlite_cleared": True, "sheets_cleared": sheets_cleared}


@router.post("/refresh-catalog", dependencies=[Depends(verify_internal_token)])
async def refresh_catalog() -> dict:
    items = await get_catalog_service().refresh(force=True)
    return {"ok": True, "sevas_loaded": len(items)}


@router.post("/flush-queue", dependencies=[Depends(verify_internal_token)])
async def flush_queue() -> dict:
    res = await flush_write_queue_job()
    return {"ok": True, **res}


@router.post("/trigger-daily-summary", dependencies=[Depends(verify_internal_token)])
async def trigger_daily_summary() -> dict:
    text = await run_daily_summary_job()
    return {"ok": True, "summary": text}
