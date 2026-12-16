from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from core.config import get_settings
from core.dates_hi import format_date_hi, today_ist
from core.logging import setup_logging
from core.models import CallbackRecord, CallLogRecord, SevaRequestRecord
from core.queue_db import get_queue_db
from notify.dispatcher import notify_daily_summary
from notify.whatsapp import WhatsAppClient
from sheets.catalog import get_catalog_service
from sheets.client import (
    TAB_CALL_LOGS,
    TAB_CALLBACKS,
    TAB_REQUESTS,
    SheetsUnavailableError,
    get_sheets_client,
)

logger = setup_logging("scheduler.jobs")

_scheduler: Optional[AsyncIOScheduler] = None


async def build_daily_summary_text(target_date: Optional[date] = None) -> str:
    """Build Hindi 8 AM daily summary: today's seva-wise counts, pending requests, pending callbacks."""
    d = target_date or today_ist()
    d_iso = d.isoformat()
    db = get_queue_db()
    sheets = get_sheets_client()

    requests_list: list[dict] = []
    callbacks_list: list[dict] = []

    if sheets.is_configured():
        try:
            req_rows = await sheets.read_all_rows(TAB_REQUESTS)
            for row in req_rows[1:]:
                if len(row) >= 13:
                    requests_list.append(
                        {
                            "seva_name": row[5].strip(),
                            "date_iso": row[6].strip(),
                            "persons": int(row[7]) if row[7].strip().isdigit() else 1,
                            "status": row[12].strip(),
                        }
                    )
            cb_rows = await sheets.read_all_rows(TAB_CALLBACKS)
            for row in cb_rows[1:]:
                if len(row) >= 7:
                    callbacks_list.append({"status": row[6].strip()})
        except SheetsUnavailableError:
            requests_list = await db.get_all_requests()
            callbacks_list = await db.get_all_callbacks()
    else:
        requests_list = await db.get_all_requests()
        callbacks_list = await db.get_all_callbacks()

    today_confirmed = [
        r for r in requests_list if r.get("date_iso") == d_iso and r.get("status") == "पक्का"
    ]
    today_all = [r for r in requests_list if r.get("date_iso") == d_iso]
    pending_all = [r for r in requests_list if r.get("status") == "लंबित"]
    pending_cbs = [c for c in callbacks_list if c.get("status") == "लंबित"]

    seva_counts: Counter[str] = Counter()
    seva_persons: Counter[str] = Counter()
    for r in today_all:
        if r.get("status") in ("लंबित", "पक्का"):
            sn = r.get("seva_name", "अन्य")
            seva_counts[sn] += 1
            seva_persons[sn] += int(r.get("persons", 1))

    lines = [
        f"🙏 जय श्री महाकाल — दैनिक सेवा सारांश ({format_date_hi(d)})",
        f"• आज कुल पक्का अनुरोध: {len(today_confirmed)} (आज कुल अनुरोध: {len(today_all)})",
    ]
    if seva_counts:
        lines.append("• आज सेवा-वार गिनती:")
        for sn, cnt in seva_counts.most_common():
            lines.append(f"  - {sn}: {cnt} अनुरोध ({seva_persons[sn]} व्यक्ति)")
    else:
        lines.append("• आज कोई सेवा अनुरोध दर्ज नहीं है।")

    lines.append(f"• कुल लंबित अनुरोध (पुष्टि शेष): {len(pending_all)}")
    lines.append(f"• लंबित कॉलबैक: {len(pending_cbs)}")
    return "\n".join(lines)


async def run_daily_summary_job() -> str:
    text = await build_daily_summary_text()
    await notify_daily_summary(text)
    logger.info("Daily 8 AM summary dispatched")
    return text


async def flush_write_queue_job() -> dict[str, int]:
    """Retry any pending SQLite write-ahead queue rows against Google Sheets / WhatsApp."""
    db = get_queue_db()
    sheets = get_sheets_client()
    wa = WhatsAppClient()

    pending = await db.get_pending_queue(limit=50)
    synced_count = 0
    retried_count = 0

    for item in pending:
        op = item["op_type"]
        payload = item["payload"]
        try:
            if op == "append_request":
                if not sheets.is_configured():
                    continue
                rec = SevaRequestRecord(**payload)
                await sheets.append_row(TAB_REQUESTS, rec.to_sheet_row())
                await db.mark_queue_synced(item["id"])
                synced_count += 1
            elif op == "append_callback":
                if not sheets.is_configured():
                    continue
                rec = CallbackRecord(**payload)
                await sheets.append_row(TAB_CALLBACKS, rec.to_sheet_row())
                await db.mark_queue_synced(item["id"])
                synced_count += 1
            elif op == "append_call_log":
                if not sheets.is_configured():
                    continue
                rec = CallLogRecord(**payload)
                await sheets.append_row(TAB_CALL_LOGS, rec.to_sheet_row())
                await db.mark_queue_synced(item["id"])
                synced_count += 1
            elif op == "notify_whatsapp_text":
                if not wa.is_configured():
                    continue
                res = await wa.send_text(payload["phone"], payload["text"])
                if res.get("ok"):
                    await db.mark_queue_synced(item["id"])
                    synced_count += 1
                else:
                    await db.mark_queue_retry(item["id"], str(res.get("error", "WA failed")))
                    retried_count += 1
        except Exception as exc:
            await db.mark_queue_retry(item["id"], str(exc))
            retried_count += 1

    if synced_count or retried_count:
        logger.info("Queue flush: synced=%d, retried=%d", synced_count, retried_count)
    return {"synced": synced_count, "retried": retried_count}


async def refresh_catalog_job() -> int:
    items = await get_catalog_service().refresh(force=True)
    return len(items)


def start_scheduler() -> AsyncIOScheduler:
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler

    settings = get_settings()
    _scheduler = AsyncIOScheduler(timezone=settings.tz or "Asia/Kolkata")
    # 1. Daily 8:00 AM IST summary
    _scheduler.add_job(
        run_daily_summary_job,
        CronTrigger(hour=8, minute=0, timezone=settings.tz or "Asia/Kolkata"),
        id="daily_8am_summary",
        replace_existing=True,
    )
    # 2. SQLite write-ahead queue retry every 60s
    _scheduler.add_job(
        flush_write_queue_job,
        IntervalTrigger(seconds=60),
        id="queue_retry_worker",
        replace_existing=True,
    )
    # 3. Catalog refresh every 5 minutes (<= 5 min SLA)
    _scheduler.add_job(
        refresh_catalog_job,
        IntervalTrigger(seconds=max(60, settings.catalog_cache_ttl_sec)),
        id="catalog_refresh",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info("APScheduler started (daily 8 AM IST summary + 60s queue retry + catalog refresh)")
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("APScheduler stopped")
