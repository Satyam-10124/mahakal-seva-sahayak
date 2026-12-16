from __future__ import annotations

from typing import Any

import httpx

from core.config import get_settings
from core.logging import setup_logging

logger = setup_logging("notify.telegram")


class TelegramClient:
    """Async Telegram Bot API client (supports team groups directly)."""

    def is_configured(self) -> bool:
        s = get_settings()
        return bool(s.telegram_bot_token and s.telegram_chat_id)

    async def send_message(self, text: str) -> dict[str, Any]:
        s = get_settings()
        if not self.is_configured():
            logger.info("[DRY-RUN Telegram] %s", text)
            return {"ok": True, "dry_run": True, "channel": "telegram"}

        url = f"https://api.telegram.org/bot{s.telegram_bot_token}/sendMessage"
        payload = {
            "chat_id": s.telegram_chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            if resp.is_success:
                logger.info("Telegram alert delivered (HTTP %d)", resp.status_code)
                return {"ok": True, "status_code": resp.status_code}
            logger.error("Telegram failed (HTTP %d): %s", resp.status_code, resp.text[:250])
            return {"ok": False, "status_code": resp.status_code, "error": resp.text[:250]}
