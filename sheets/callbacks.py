from __future__ import annotations

import asyncio
import uuid
from typing import Optional

from core.dates_hi import now_ist
from core.logging import setup_logging
from core.models import CallbackCreate, CallbackRecord
from core.phone import normalize_indian_phone
from core.queue_db import get_queue_db
from sheets.client import TAB_CALLBACKS, SheetsUnavailableError, get_sheets_client

logger = setup_logging("sheets.callbacks")


class CallbackService:
    async def _background_sync_callback(self, queue_id: int, record: CallbackRecord) -> None:
        sheets = get_sheets_client()
        db = get_queue_db()
        if not sheets.is_configured():
            return
        try:
            await sheets.append_row(TAB_CALLBACKS, record.to_sheet_row())
            await db.mark_queue_synced(queue_id)
        except SheetsUnavailableError as exc:
            await db.mark_queue_retry(queue_id, str(exc))

    async def create_callback(
        self, payload: CallbackCreate, non_blocking: bool = True
    ) -> tuple[CallbackRecord, bool]:
        now_dt = now_ist()
        callback_id = f"CB-{now_dt.strftime('%m%d')}-{uuid.uuid4().hex[:4].upper()}"
        phone_norm = normalize_indian_phone(payload.phone)

        record = CallbackRecord(
            callback_id=callback_id,
            created_at=now_dt.strftime("%Y-%m-%d %H:%M:%S"),
            phone=phone_norm,
            name=payload.name.strip(),
            question_summary=payload.question_summary.strip(),
            reason=payload.reason.strip(),
            status="लंबित",
            call_id=payload.call_id,
        )

        db = get_queue_db()
        await db.save_callback_mirror(record.model_dump())
        queue_id = await db.enqueue("append_callback", record.model_dump())

        sheets = get_sheets_client()
        synced = False
        if sheets.is_configured():
            if non_blocking:
                asyncio.create_task(self._background_sync_callback(queue_id, record))
            else:
                try:
                    await sheets.append_row(TAB_CALLBACKS, record.to_sheet_row())
                    await db.mark_queue_synced(queue_id)
                    synced = True
                except SheetsUnavailableError as exc:
                    await db.mark_queue_retry(queue_id, str(exc))

        logger.info("Callback %s recorded (phone=%s, async_queued=%s)", callback_id, phone_norm, not synced)
        return record, synced


_callback_service: Optional[CallbackService] = None


def get_callback_service() -> CallbackService:
    global _callback_service
    if _callback_service is None:
        _callback_service = CallbackService()
    return _callback_service
