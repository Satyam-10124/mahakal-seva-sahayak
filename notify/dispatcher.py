from __future__ import annotations

from typing import Any

from core.config import get_settings
from core.logging import setup_logging
from core.models import CallbackRecord, SevaRequestRecord, StatusChangeWebhook
from core.queue_db import get_queue_db
from notify.telegram import TelegramClient
from notify.whatsapp import WhatsAppClient

logger = setup_logging("notify.dispatcher")

_wa = WhatsAppClient()
_tg = TelegramClient()


async def _send_to_team(
    text: str, template_name: str, template_params: list[str]
) -> list[dict[str, Any]]:
    settings = get_settings()
    results: list[dict[str, Any]] = []

    if settings.notify_channel == "telegram":
        res = await _tg.send_message(text)
        results.append(res)
        return results

    team_nums = settings.team_number_list
    if not team_nums:
        logger.info("[DRY-RUN Team Alert] %s", text)
        return [{"ok": True, "dry_run": True, "message": text}]

    for num in team_nums:
        try:
            res = await _wa.send_template(
                to_phone=num,
                template_name=template_name,
                body_params=template_params,
                fallback_text=text,
            )
            results.append(res)
            if not res.get("ok"):
                await get_queue_db().enqueue(
                    "notify_whatsapp_text", {"phone": num, "text": text}
                )
        except Exception as exc:
            logger.warning("Team WhatsApp send failed; queued for retry: %s", exc)
            await get_queue_db().enqueue("notify_whatsapp_text", {"phone": num, "text": text})
            results.append({"ok": False, "queued": True, "error": str(exc)})
    return results


async def notify_new_request(record: SevaRequestRecord) -> list[dict[str, Any]]:
    text = (
        f"🙏 नई सेवा अनुरोध: {record.name}, {record.seva_name}, {record.date_iso}, "
        f"{record.persons} व्यक्ति, 📞 {record.phone} (ID: {record.request_id})"
    )
    return await _send_to_team(
        text=text,
        template_name="seva_new_request_team",
        template_params=[
            record.name,
            record.seva_name,
            record.date_iso,
            str(record.persons),
            record.phone,
        ],
    )


async def notify_new_callback(record: CallbackRecord) -> list[dict[str, Any]]:
    who = f"{record.name} ({record.phone})" if record.name else record.phone
    text = f"📞 कॉलबैक: {who} — {record.question_summary} (कारण: {record.reason})"
    return await _send_to_team(
        text=text,
        template_name="seva_new_callback_team",
        template_params=[record.phone, record.question_summary],
    )


async def notify_bhakt_status_change(
    payload: StatusChangeWebhook, seva_instructions: str = ""
) -> dict[str, Any]:
    """Notify bhakt automatically when staff set स्थिति to 'पक्का' or 'रद्द'."""
    status = payload.new_status.strip()
    if status == "पक्का":
        instr = seva_instructions or (payload.remarks or "कृपया समय से पूर्व मूल आधार कार्ड के साथ पधारें।")
        text = (
            f"जय श्री महाकाल 🙏 {payload.seva_name} {payload.date_iso} के लिए "
            f"आपका अनुरोध पक्का हुआ। {instr}"
        )
        template_name = "seva_confirmed_bhakt"
        params = [payload.seva_name, payload.date_iso, instr]
    elif status == "रद्द":
        text = (
            f"क्षमा करें, {payload.seva_name} {payload.date_iso} उपलब्ध नहीं। "
            f"कृपया पुनः संपर्क करें।"
        )
        template_name = "seva_cancelled_bhakt"
        params = [payload.seva_name, payload.date_iso]
    else:
        return {"ok": True, "skipped": True, "reason": f"No bhakt alert for status '{status}'"}

    settings = get_settings()
    if settings.notify_channel == "telegram" and not _wa.is_configured():
        return await _tg.send_message(f"[भक्त सूचना → {payload.phone}]\n{text}")

    try:
        res = await _wa.send_template(
            to_phone=payload.phone,
            template_name=template_name,
            body_params=params,
            fallback_text=text,
        )
        if not res.get("ok"):
            await get_queue_db().enqueue(
                "notify_whatsapp_text", {"phone": payload.phone, "text": text}
            )
        return res
    except Exception as exc:
        logger.warning("Bhakt notification failed; queued for retry: %s", exc)
        await get_queue_db().enqueue("notify_whatsapp_text", {"phone": payload.phone, "text": text})
        return {"ok": False, "queued": True, "error": str(exc)}


async def notify_daily_summary(summary_text: str) -> list[dict[str, Any]]:
    return await _send_to_team(
        text=summary_text,
        template_name="seva_daily_summary_team",
        template_params=[summary_text[:900]],
    )
