from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from api.auth import verify_internal_token
from core.dates_hi import parse_hindi_number
from core.logging import setup_logging
from core.models import CallbackCreate, SevaRequestCreate
from core.phone import format_phone_digit_by_digit, normalize_indian_phone
from core.tts_normalize_hi import format_phone_grouped_hi
from notify.dispatcher import notify_new_callback, notify_new_request
from sheets.callbacks import get_callback_service
from sheets.catalog import get_catalog_service
from sheets.requests import get_request_service

logger = setup_logging("api.routes.tools")
router = APIRouter(prefix="/tools", tags=["tools"], dependencies=[Depends(verify_internal_token)])


async def execute_tool(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Unified async tool executor — never blocks voice calls on Sheets/WhatsApp network I/O."""
    catalog = get_catalog_service()
    req_svc = get_request_service()
    cb_svc = get_callback_service()

    if tool_name == "get_seva_info":
        seva_id = (args.get("seva_id") or "").strip()
        if seva_id:
            seva = await catalog.find_seva(seva_id)
            if not seva:
                return {
                    "found": False,
                    "message": "यह सेवा हमारी सूची में नहीं मिली।",
                    "available_sevas": [
                        {"seva_id": s.seva_id, "seva_name": s.seva_name}
                        for s in await catalog.get_all_sevas()
                        if s.active
                    ],
                }
            return {"found": True, "seva": seva.model_dump()}

        all_sevas = await catalog.get_all_sevas()
        general = await catalog.get_general_info()
        return {
            "found": True,
            "sevas": [s.model_dump() for s in all_sevas],
            "general_info": [g.model_dump() for g in general],
        }

    if tool_name == "check_availability":
        seva_id = str(args.get("seva_id") or "").strip()
        raw_date = str(args.get("date") or "").strip()
        persons_raw = args.get("persons", 1)
        persons = (
            persons_raw
            if isinstance(persons_raw, int)
            else (parse_hindi_number(str(persons_raw)) or 1)
        )
        result = await req_svc.check_availability(seva_id, raw_date, persons=persons)
        return result.model_dump()

    if tool_name == "create_request":
        persons_raw = args.get("persons", 1)
        persons = (
            persons_raw
            if isinstance(persons_raw, int)
            else (parse_hindi_number(str(persons_raw)) or 1)
        )
        payload = SevaRequestCreate(
            seva_id=str(args.get("seva_id") or "").strip(),
            date=str(args.get("date") or "").strip(),
            persons=persons,
            name=str(args.get("name") or "").strip(),
            phone=str(args.get("phone") or "").strip(),
            city=str(args.get("city") or "उज्जैन").strip(),
            notes=str(args.get("notes") or "").strip(),
            call_id=str(args.get("call_id") or "").strip(),
        )
        try:
            record, synced = await req_svc.create_request(payload, non_blocking=True)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        # Fire WhatsApp team alert asynchronously so Gauri responds immediately (<50ms)
        asyncio.create_task(notify_new_request(record))
        return {
            "ok": True,
            "request_id": record.request_id,
            "status": record.status,  # Always 'लंबित'
            "seva_name": record.seva_name,
            "date_iso": record.date_iso,
            "persons": record.persons,
            "phone_readback": format_phone_digit_by_digit(record.phone),
            "phone_grouped_hi": format_phone_grouped_hi(record.phone),
            "repeat_bhakt": record.repeat_bhakt,
            "synced_to_sheets": synced,
            "team_notified": True,
            "message": "आपका नाम लिख लिया है जी। टीम पक्का करके आपको व्हाट्सऐप पर बता देगी।",
        }

    if tool_name == "get_request_status":
        phone = normalize_indian_phone(str(args.get("phone") or ""))
        records = await req_svc.get_request_status(phone)
        return {
            "found": len(records) > 0,
            "phone": phone,
            "requests": records,
        }

    if tool_name == "create_callback":
        payload = CallbackCreate(
            phone=str(args.get("phone") or "").strip(),
            name=str(args.get("name") or "").strip(),
            question_summary=str(args.get("question_summary") or "").strip(),
            reason=str(args.get("reason") or "अतिरिक्त जानकारी आवश्यक").strip(),
            call_id=str(args.get("call_id") or "").strip(),
        )
        record, synced = await cb_svc.create_callback(payload, non_blocking=True)
        asyncio.create_task(notify_new_callback(record))
        return {
            "ok": True,
            "callback_id": record.callback_id,
            "status": record.status,
            "synced_to_sheets": synced,
            "team_notified": True,
            "message": "मैं पंडित जी की टीम से आपको कॉल करवाती हूँ जी।",
        }

    if tool_name == "end_call":
        return {"ok": True, "action": "end_call", "farewell": "जय श्री महाकाल।"}

    raise HTTPException(status_code=404, detail=f"Unknown tool: {tool_name}")


@router.post("/{tool_name}")
async def handle_tool_call(tool_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    logger.info("Tool call received: %s", tool_name)
    return await execute_tool(tool_name, payload)
