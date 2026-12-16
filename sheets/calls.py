from __future__ import annotations

from typing import Optional

from core.cost import calculate_call_cost
from core.dates_hi import now_ist
from core.logging import setup_logging
from core.models import CallEndPayload, CallLogRecord
from core.phone import normalize_indian_phone
from core.queue_db import get_queue_db
from sheets.client import TAB_CALL_LOGS, SheetsUnavailableError, get_sheets_client

logger = setup_logging("sheets.calls")


class CallLogService:
    async def log_call(self, payload: CallEndPayload, summary_text: str) -> tuple[CallLogRecord, bool]:
        cost = calculate_call_cost(payload.duration_sec)
        started = payload.started_at or now_ist().strftime("%Y-%m-%d %H:%M:%S")
        phone_norm = normalize_indian_phone(payload.phone)
        p50 = payload.latency_p50_ms if payload.latency_p50_ms is not None else payload.first_response_latency_ms

        record = CallLogRecord(
            call_id=payload.call_id,
            started_at=started,
            duration_sec=int(round(payload.duration_sec)),
            phone=phone_norm,
            language=payload.language,
            topic=payload.topic,
            summary=summary_text.strip()[:500],
            estimated_cost_inr=cost.total_inr,
            latency_p50_ms=p50,
            latency_p90_ms=payload.latency_p90_ms,
            interruptions=payload.interruptions,
            repeats=payload.repeats,
            mid_call_hangup=payload.mid_call_hangup,
        )

        db = get_queue_db()
        await db.save_call_mirror(record.model_dump(), latency_ms=p50)

        sheets = get_sheets_client()
        synced = False
        if sheets.is_configured():
            try:
                await sheets.append_row(TAB_CALL_LOGS, record.to_sheet_row())
                synced = True
            except SheetsUnavailableError as exc:
                logger.warning("Sheets offline — queuing call log %s: %s", payload.call_id, exc)
                await db.enqueue("append_call_log", record.model_dump())
        else:
            await db.enqueue("append_call_log", record.model_dump())

        logger.info(
            "Call %s logged (dur=%ds, cost=₹%.2f, p50=%sms, int=%d, rep=%d, phone=%s, synced=%s)",
            record.call_id,
            record.duration_sec,
            record.estimated_cost_inr,
            record.latency_p50_ms,
            record.interruptions,
            record.repeats,
            record.phone,
            synced,
        )
        return record, synced


_call_log_service: Optional[CallLogService] = None


def get_call_log_service() -> CallLogService:
    global _call_log_service
    if _call_log_service is None:
        _call_log_service = CallLogService()
    return _call_log_service
