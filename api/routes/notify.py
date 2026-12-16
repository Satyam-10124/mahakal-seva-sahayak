from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException

from api.auth import verify_apps_script_hmac
from core.logging import setup_logging
from core.models import StatusChangeWebhook
from core.queue_db import get_queue_db
from notify.dispatcher import notify_bhakt_status_change
from sheets.catalog import get_catalog_service

logger = setup_logging("api.routes.notify")
router = APIRouter(prefix="/notify", tags=["notify"])


@router.post("/status")
async def status_change_webhook(raw_body: bytes = Depends(verify_apps_script_hmac)) -> dict:
    """Called by Google Apps Script onEdit.gs when staff change स्थिति in सभी अनुरोध."""
    try:
        data = json.loads(raw_body.decode("utf-8"))
        payload = StatusChangeWebhook(**data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid payload: {exc}") from exc

    # Update local SQLite mirror immediately
    await get_queue_db().update_request_status_mirror(payload.request_id, payload.new_status)

    # Enrich confirmation message with catalog dress code / documents / instructions
    seva_instructions = ""
    seva = await get_catalog_service().find_seva(payload.seva_name)
    if seva:
        parts = [p for p in (seva.documents, seva.dress_code, seva.rules) if p]
        seva_instructions = " | ".join(parts)
    if payload.remarks:
        seva_instructions = (
            f"{seva_instructions} ({payload.remarks})" if seva_instructions else payload.remarks
        )

    result = await notify_bhakt_status_change(payload, seva_instructions=seva_instructions)
    logger.info(
        "Status webhook processed: request=%s new_status=%s ok=%s",
        payload.request_id,
        payload.new_status,
        result.get("ok"),
    )
    return {
        "ok": True,
        "request_id": payload.request_id,
        "new_status": payload.new_status,
        "notification": result,
    }
