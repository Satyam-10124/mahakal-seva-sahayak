from __future__ import annotations

from typing import Any, Optional

import httpx

from core.config import get_settings
from core.logging import setup_logging
from core.phone import mask_phone, normalize_indian_phone

logger = setup_logging("notify.whatsapp")

GRAPH_API_VERSION = "v21.0"


class WhatsAppClient:
    """Async Meta WhatsApp Cloud API sender (text & pre-approved Hindi templates)."""

    def is_configured(self) -> bool:
        s = get_settings()
        return bool(s.whatsapp_token and s.whatsapp_phone_id)

    async def send_text(self, to_phone: str, body: str) -> dict[str, Any]:
        s = get_settings()
        phone = normalize_indian_phone(to_phone)
        if not self.is_configured():
            logger.info("[DRY-RUN WhatsApp] to=%s | %s", mask_phone(phone), body)
            return {"ok": True, "dry_run": True, "channel": "whatsapp"}

        url = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{s.whatsapp_phone_id}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": phone,
            "type": "text",
            "text": {"preview_url": False, "body": body},
        }
        headers = {
            "Authorization": f"Bearer {s.whatsapp_token}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if resp.is_success:
                logger.info("WhatsApp sent to %s (HTTP %d)", mask_phone(phone), resp.status_code)
                return {"ok": True, "status_code": resp.status_code, "data": resp.json()}
            logger.error("WhatsApp failed to %s (HTTP %d): %s", mask_phone(phone), resp.status_code, resp.text[:250])
            return {"ok": False, "status_code": resp.status_code, "error": resp.text[:250]}

    async def send_template(
        self,
        to_phone: str,
        template_name: str,
        body_params: list[str],
        language_code: str = "hi",
        fallback_text: Optional[str] = None,
    ) -> dict[str, Any]:
        """Send an approved WhatsApp template; falls back to text in dry-run or demo mode."""
        s = get_settings()
        phone = normalize_indian_phone(to_phone)
        if not self.is_configured():
            logger.info(
                "[DRY-RUN WhatsApp Template:%s] to=%s | %s",
                template_name,
                mask_phone(phone),
                fallback_text or " | ".join(body_params),
            )
            return {"ok": True, "dry_run": True, "channel": "whatsapp", "template": template_name}

        url = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{s.whatsapp_phone_id}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "to": phone,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language_code},
                "components": [
                    {
                        "type": "body",
                        "parameters": [{"type": "text", "text": str(p)} for p in body_params],
                    }
                ],
            },
        }
        headers = {
            "Authorization": f"Bearer {s.whatsapp_token}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if resp.is_success:
                logger.info("WhatsApp template '%s' sent to %s", template_name, mask_phone(phone))
                return {"ok": True, "status_code": resp.status_code, "data": resp.json()}
            # If template is not yet approved during demo, attempt text fallback
            if fallback_text:
                logger.warning(
                    "Template '%s' returned HTTP %d; attempting text fallback",
                    template_name,
                    resp.status_code,
                )
                return await self.send_text(phone, fallback_text)
            return {"ok": False, "status_code": resp.status_code, "error": resp.text[:250]}
