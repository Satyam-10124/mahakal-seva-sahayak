"""Main voice & text agent runner for Mahakal Seva Sahayak.

Supports:
- Voice transports: --transport webrtc | twilio | exotel
- TextConversationAgent (used by tests/simulate_call.py for Phase 2 CLI testing
  and acceptance testing, supporting live LLM tool-calling + deterministic offline mode).
"""
from __future__ import annotations

import argparse
import json
import re
import time
import uuid
from typing import Any, Optional

import httpx
import uvicorn

from agent.pipeline import build_system_prompt, get_greeting_hi
from agent.tools import TOOL_SCHEMAS, call_backend_tool, report_call_end
from agent.turn_control import CallTurnMetrics
from core.config import get_settings
from core.dates_hi import format_date_hi, parse_hindi_date, parse_hindi_number
from core.logging import setup_logging
from core.phone import normalize_indian_phone
from core.tts_normalize_hi import format_phone_grouped_hi, tts_normalize_hi
from sheets.catalog import get_catalog_service

logger = setup_logging("agent.bot")


class TextConversationAgent:
    """Async text-mode conversational agent with exact tool-calling flow.

    Uses configured live LLM (GEMINI / SARVAM / OPENAI) when API quota is active,
    and automatically falls back to a strict catalog-grounded Hindi state machine
    when offline or when quota is exhausted (for reliable local demos & CI tests).
    """

    def __init__(
        self,
        caller_phone: str = "9826012345",
        use_http_tools: bool = False,
        force_offline_brain: bool = False,
    ) -> None:
        self.call_id = f"SIM-{uuid.uuid4().hex[:8].upper()}"
        self.caller_phone = normalize_indian_phone(caller_phone)
        self.use_http_tools = use_http_tools
        self.force_offline_brain = force_offline_brain
        self.messages: list[dict[str, Any]] = []
        self.transcript: list[str] = []
        self.started_at = time.monotonic()
        self.first_latency_ms: Optional[float] = None
        self.metrics = CallTurnMetrics()
        self.topic = "info"
        self.ended = False

        # Slot state for deterministic offline fallback mode
        self._slots: dict[str, Any] = {"phone": self.caller_phone}
        self._awaiting_confirm = False
        self._confused_count = 0
        self._silence_count = 0

    async def start(self) -> str:
        system_prompt = await build_system_prompt(caller_phone=self.caller_phone)
        self.messages = [{"role": "system", "content": system_prompt}]
        is_repeat = "फिर से स्वागत है" in system_prompt
        greeting = get_greeting_hi(repeat_bhakt=is_repeat)
        self.messages.append({"role": "assistant", "content": greeting})
        self.transcript.append(f"Assistant: {greeting}")
        return greeting

    async def _call_openai_compat_llm(
        self, base_url: str, api_key: str, model: str, header_name: str = "Authorization"
    ) -> Optional[dict[str, Any]]:
        headers = {"Content-Type": "application/json"}
        if header_name == "Authorization":
            headers["Authorization"] = f"Bearer {api_key}"
        else:
            headers[header_name] = api_key

        payload = {
            "model": model,
            "messages": self.messages,
            "tools": TOOL_SCHEMAS,
            "tool_choice": "auto",
            "temperature": 0.2,
            "max_tokens": 220,
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(f"{base_url.rstrip('/')}/chat/completions", json=payload, headers=headers)
            if not resp.is_success:
                logger.warning("LLM API %s returned HTTP %d: %s", model, resp.status_code, resp.text[:180])
                return None
            return resp.json()

    async def _try_live_llm_turn(self) -> Optional[str]:
        if self.force_offline_brain:
            return None
        settings = get_settings()
        provider = settings.llm_provider.upper()

        for _ in range(4):  # Up to 4 chained tool calls per turn
            data: Optional[dict[str, Any]] = None
            if provider == "SARVAM" and settings.sarvam_api_key:
                data = await self._call_openai_compat_llm(
                    "https://api.sarvam.ai/v1",
                    settings.sarvam_api_key,
                    settings.sarvam_llm_model,
                    header_name="api-subscription-key",
                )
            elif provider == "OPENAI" and settings.openai_api_key:
                data = await self._call_openai_compat_llm(
                    "https://api.openai.com/v1",
                    settings.openai_api_key,
                    settings.openai_model,
                )
            elif provider == "GEMINI" and settings.gemini_api_key:
                data = await self._call_openai_compat_llm(
                    "https://generativelanguage.googleapis.com/v1beta/openai",
                    settings.gemini_api_key,
                    settings.gemini_model,
                )

            if not data:
                return None

            choice = data.get("choices", [{}])[0]
            msg = choice.get("message", {})
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                reply = (msg.get("content") or "").strip()
                if reply:
                    self.messages.append({"role": "assistant", "content": reply})
                    return reply
                return None

            self.messages.append(msg)
            for tc in tool_calls:
                fn = tc.get("function", {})
                t_name = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                res = await call_backend_tool(
                    t_name, args, call_id=self.call_id, use_http=self.use_http_tools
                )
                if t_name == "create_request" and res.get("ok"):
                    self.topic = "request"
                elif t_name == "create_callback" and res.get("ok"):
                    self.topic = "callback"
                elif t_name == "end_call":
                    self.ended = True
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", t_name),
                        "name": t_name,
                        "content": json.dumps(res, ensure_ascii=False),
                    }
                )
        return None

    async def _deterministic_turn(self, user_text: str) -> str:
        """Strict catalog-grounded Hindi state machine (offline / zero-quota demo mode)."""
        text = user_text.strip()
        low = text.lower()

        # Silence handling
        if not text:
            self._silence_count += 1
            if self._silence_count >= 2:
                await call_backend_tool("end_call", {}, call_id=self.call_id, use_http=self.use_http_tools)
                self.ended = True
                return "जी, लगता है आवाज़ नहीं आ रही। जय श्री महाकाल।"
            return "जी, आप लाइन पर हैं?"
        self._silence_count = 0

        # End call intent
        if any(w in low for w in ("धन्यवाद", "शुक्रिया", "bye", "thank", "बस इतना", "बाय")):
            await call_backend_tool("end_call", {}, call_id=self.call_id, use_http=self.use_http_tools)
            self.ended = True
            return "जय श्री महाकाल।"

        # Escalation / Pandit ji request
        if any(w in low for w in ("पंडित जी से बात", "pandit ji", "नाराज़", "angry", "बात कराओ")):
            await call_backend_tool(
                "create_callback",
                {
                    "phone": self._slots.get("phone") or self.caller_phone,
                    "name": self._slots.get("name", ""),
                    "question_summary": text,
                    "reason": "पंडित जी से बात का अनुरोध",
                },
                call_id=self.call_id,
                use_http=self.use_http_tools,
            )
            self.topic = "callback"
            return "मैं पंडित जी की टीम से आपको कॉल करवाती हूँ जी।"

        # Status check intent
        if any(w in low for w in ("स्टेटस", "status", "स्थिति", "पक्का हुआ")):
            res = await call_backend_tool(
                "get_request_status",
                {"phone": self._slots.get("phone") or self.caller_phone},
                call_id=self.call_id,
                use_http=self.use_http_tools,
            )
            reqs = res.get("requests") or []
            if not reqs:
                return "जी, इस नंबर पर अभी कोई सेवा अनुरोध दर्ज नहीं मिला। क्या आप नया अनुरोध दर्ज कराना चाहते हैं?"
            latest = reqs[0]
            return f"जी, आपका {latest['seva_name']} ({latest['date_iso']}) अनुरोध अभी '{latest['status']}' स्थिति में है।"

        # Confirmation step for pending booking
        if self._awaiting_confirm:
            if any(w in low for w in ("हाँ", "हां", "सही", "जी हाँ", "yes", "ok", "thik", "ठीक", "bilkul")):
                res = await call_backend_tool(
                    "create_request",
                    {
                        "seva_id": self._slots["seva_id"],
                        "date": self._slots["date_iso"],
                        "persons": self._slots["persons"],
                        "name": self._slots["name"],
                        "phone": self._slots["phone"],
                        "city": self._slots.get("city", "उज्जैन"),
                        "notes": self._slots.get("notes", ""),
                    },
                    call_id=self.call_id,
                    use_http=self.use_http_tools,
                )
                self._awaiting_confirm = False
                if res.get("ok"):
                    self.topic = "request"
                    self._slots = {"phone": self.caller_phone}
                    return "आपका नाम लिख लिया है जी। टीम पक्का करके आपको व्हाट्सऐप पर बता देगी।"
                return f"माफ़ कीजिए जी, {res.get('error', 'अभी थोड़ी दिक्कत है, टीम आपको कॉल करेगी।')}"

            # Handle mid-flow correction!
            corrected = False
            new_persons = parse_hindi_number(text)
            if new_persons and 1 <= new_persons <= 50 and any(k in low for k in ("व्यक्ति", "लोग", "person", "नहीं")):
                self._slots["persons"] = new_persons
                corrected = True
            new_date = parse_hindi_date(text)
            if new_date:
                self._slots["date_iso"] = new_date.isoformat()
                corrected = True
            phone_m = re.search(r"(?:\+?91[\s-]?)?([6-9]\d{9})", text)
            if phone_m:
                self._slots["phone"] = normalize_indian_phone(phone_m.group(1))
                corrected = True
            if corrected:
                return self._format_readback()
            self._awaiting_confirm = False
            return "जी, कृपया बताएँ कि कौन-सा विवरण सुधारना है?"

        # Detect seva mention
        catalog = get_catalog_service()
        seva = await catalog.find_seva(text)
        if seva:
            self._slots["seva_id"] = seva.seva_id
            self._slots["seva_name"] = seva.seva_name

        # Pure info Q&A if asking time/dress/rules/dakshina without booking intent
        is_booking = any(
            w in low for w in ("बुक", "book", "अनुरोध", "request", "करना है", "कराना", "जाना है", "चाहिए")
        ) or bool(self._slots.get("in_booking"))

        is_info_q = any(
            w in low
            for w in ("समय", "कब", "टाइम", "time", "पहन", "ड्रेस", "dress", "कपड़", "दस्तावेज़", "आधार", "दक्षिणा", "शुल्क", "नियम", "पार्किंग", "प्रसाद")
        )

        if is_info_q and not is_booking:
            if seva:
                info = await call_backend_tool(
                    "get_seva_info", {"seva_id": seva.seva_id}, call_id=self.call_id, use_http=self.use_http_tools
                )
                s = info["seva"]
                parts = [f"जी, {s['seva_name']} का समय {s['timing']} है।"]
                if any(w in low for w in ("पहन", "ड्रेस", "dress", "कपड़")):
                    parts.append(f"ड्रेस कोड: {s['dress_code']}।")
                if any(w in low for w in ("दस्तावेज़", "आधार", "id")):
                    parts.append(f"ज़रूरी दस्तावेज़: {s['documents']}।")
                if any(w in low for w in ("दक्षिणा", "शुल्क", "fee", "price")):
                    parts.append(f"दक्षिणा/शुल्क: {s['dakshina']}।")
                return " ".join(parts)
            # Check general info FAQs
            gen_list = await catalog.get_general_info()
            for g in gen_list:
                if any(tok in low for tok in g.topic.lower().split()):
                    return f"जी, {g.details}"

        # Booking slot filling
        if is_booking or "seva_id" in self._slots:
            self._slots["in_booking"] = True

            # Extract date if present
            if "date_iso" not in self._slots:
                parsed_d = parse_hindi_date(text)
                if parsed_d:
                    avail = await call_backend_tool(
                        "check_availability",
                        {
                            "seva_id": self._slots.get("seva_id", "BHASM"),
                            "date": parsed_d.isoformat(),
                            "persons": self._slots.get("persons", 1),
                        },
                        call_id=self.call_id,
                        use_http=self.use_http_tools,
                    )
                    if not avail.get("available"):
                        return f"क्षमा करें जी, {avail.get('reason')}"
                    self._slots["date_iso"] = avail["date_iso"]
                    self._slots["seva_id"] = avail["seva_id"]
                    self._slots["seva_name"] = avail["seva_name"]

            # Extract persons
            if "persons" not in self._slots:
                if re.search(r"(व्यक्ति|लोग|member|person|जने|आदमी)", low) or (
                    "date_iso" in self._slots and parse_hindi_number(text) is not None and not re.search(r"[6-9]\d{9}", text)
                ):
                    num = parse_hindi_number(text)
                    if num and 1 <= num <= 50:
                        self._slots["persons"] = num

            # Extract phone if spoken explicitly
            phone_m = re.search(r"(?:\+?91[\s-]?)?([6-9]\d{9})", text)
            if phone_m:
                self._slots["phone"] = normalize_indian_phone(phone_m.group(1))
                self._slots["phone_confirmed"] = True

            # Extract name / city when explicitly prompted
            if self._slots.get("expecting") == "name" and not phone_m:
                self._slots["name"] = text
                self._slots["expecting"] = None
            elif self._slots.get("expecting") == "city":
                self._slots["city"] = text
                self._slots["expecting"] = None
            elif self._slots.get("expecting") == "phone":
                if any(w in low for w in ("हाँ", "हां", "यही", "सही", "yes")):
                    self._slots["phone_confirmed"] = True
                elif phone_m:
                    self._slots["phone"] = normalize_indian_phone(phone_m.group(1))
                    self._slots["phone_confirmed"] = True
                self._slots["expecting"] = None

            # Ask next missing slot in exact PRD order
            if "seva_id" not in self._slots:
                return "जी, आप कौन-सी सेवा के लिए अनुरोध करना चाहते हैं? (जैसे भस्म आरती, श्रृंगार, अभिषेक या दर्शन)"
            if "date_iso" not in self._slots:
                return f"जी, {self._slots['seva_name']} के लिए आप किस तारीख को पधारना चाहते हैं?"
            if "persons" not in self._slots:
                return "जी, कुल कितने व्यक्ति होंगे?"
            if "name" not in self._slots:
                self._slots["expecting"] = "name"
                return "कृपया अपना शुभ नाम बताइए जी।"
            if not self._slots.get("phone_confirmed"):
                self._slots["expecting"] = "phone"
                return f"क्या आपका फ़ोन नंबर {format_phone_grouped_hi(self._slots['phone'])} ही है जी?"
            if "city" not in self._slots:
                self._slots["expecting"] = "city"
                return "आप किस शहर से पधार रहे हैं जी?"

            # All required slots gathered -> Human conversational read-back
            self._awaiting_confirm = True
            return self._format_readback()

        # Unknown question -> callback
        await call_backend_tool(
            "create_callback",
            {
                "phone": self.caller_phone,
                "name": self._slots.get("name", ""),
                "question_summary": text,
                "reason": "सूची से बाहर प्रश्न",
            },
            call_id=self.call_id,
            use_http=self.use_http_tools,
        )
        self.topic = "callback"
        return "इसकी पक्की जानकारी हमारी टीम आपको कॉल करके देगी जी। मैं पंडित जी की टीम से आपको कॉल करवाती हूँ।"

    def _format_readback(self) -> str:
        from datetime import date

        d_words = format_date_hi(date.fromisoformat(self._slots["date_iso"]))
        grouped = format_phone_grouped_hi(self._slots["phone"])
        return (
            f"तो {d_words}, {self._slots['persons']} लोग, {self._slots['seva_name']} के लिए, "
            f"नाम {self._slots['name']}, {self._slots['city']} से, और फ़ोन {grouped}। सही है जी?"
        )

    async def reply(self, user_text: str) -> str:
        t0 = time.monotonic()
        self.messages.append({"role": "user", "content": user_text})
        self.transcript.append(f"Bhakt: {user_text}")

        reply_text = await self._try_live_llm_turn()
        if not reply_text:
            reply_text = await self._deterministic_turn(user_text)
            self.messages.append({"role": "assistant", "content": reply_text})

        # Normalize to warm spoken Hindi & enforce zero banned words before speech/output
        spoken = tts_normalize_hi(reply_text)
        elapsed_ms = (time.monotonic() - t0) * 1000
        self.metrics.record_turn_latency(elapsed_ms)
        if self.first_latency_ms is None:
            self.first_latency_ms = round(elapsed_ms, 1)
        if "फिर से बोलिए" in spoken:
            self.metrics.repeats += 1

        self.transcript.append(f"Assistant: {spoken}")
        return spoken

    async def finish(self) -> dict[str, Any]:
        duration_sec = max(1.0, time.monotonic() - self.started_at)
        self.metrics.mid_call_hangup = not self.ended and len(self.transcript) > 2
        return await report_call_end(
            call_id=self.call_id,
            duration_sec=duration_sec,
            phone=self.caller_phone,
            language="hi-IN",
            topic=self.topic,
            transcript="\n".join(self.transcript),
            first_response_latency_ms=self.first_latency_ms,
            latency_p50_ms=self.metrics.p50_ms,
            latency_p90_ms=self.metrics.p90_ms,
            interruptions=self.metrics.interruptions,
            repeats=self.metrics.repeats,
            mid_call_hangup=self.metrics.mid_call_hangup,
            use_http=self.use_http_tools,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Mahakal Seva Sahayak Voice Bot")
    parser.add_argument(
        "--transport",
        choices=["webrtc", "twilio", "exotel"],
        default="webrtc",
        help="Voice transport to serve",
    )
    parser.add_argument("--host", default=get_settings().host)
    parser.add_argument("--port", type=int, default=get_settings().agent_port)
    args = parser.parse_args()

    if args.transport == "webrtc":
        from agent.transports.webrtc import create_webrtc_app

        app = create_webrtc_app()
    elif args.transport == "twilio":
        from agent.transports.twilio import create_twilio_app

        app = create_twilio_app()
    else:
        from agent.transports.exotel import create_exotel_app

        app = create_exotel_app()

    logger.info("Starting voice agent on transport=%s (%s:%d)", args.transport, args.host, args.port)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
