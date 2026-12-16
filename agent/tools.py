from __future__ import annotations

from typing import Any, Optional

import httpx

from api.routes.tools import execute_tool
from core.config import get_settings
from core.logging import setup_logging

logger = setup_logging("agent.tools")

# OpenAI / Sarvam / Gemini compatible JSON schema tool declarations
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_seva_info",
            "description": "अधिकृत सेवा सूची से किसी विशेष सेवा या सभी सेवाओं की जानकारी प्राप्त करें।",
            "parameters": {
                "type": "object",
                "properties": {
                    "seva_id": {
                        "type": "string",
                        "description": "सेवा का ID या नाम (जैसे BHASM, SHRINGAR, SANDHYA, SHAYAN, DARSHAN, ABHISHEK, PUJA)। सभी सेवाओं के लिए खाली छोड़ें।",
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_availability",
            "description": "किसी सेवा के लिए दी गई तारीख पर उपलब्धता, अग्रिम सीमा और शेष स्थान की जाँच करें।",
            "parameters": {
                "type": "object",
                "properties": {
                    "seva_id": {"type": "string", "description": "सेवा का ID या नाम (जैसे BHASM, SHRINGAR)।"},
                    "date": {"type": "string", "description": "तारीख (YYYY-MM-DD या हिंदी में जैसे कल, परसों, 20 दिसंबर)।"},
                    "persons": {"type": "integer", "description": "व्यक्तियों की संख्या (डिफ़ॉल्ट 1)।"},
                },
                "required": ["seva_id", "date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_request",
            "description": "भक्त की पुष्टि ('सही है जी?') के बाद नया सेवा अनुरोध दर्ज करें। स्थिति हमेशा 'लंबित' रहेगी।",
            "parameters": {
                "type": "object",
                "properties": {
                    "seva_id": {"type": "string", "description": "सेवा ID या नाम।"},
                    "date": {"type": "string", "description": "तारीख (ISO या हिंदी)।"},
                    "persons": {"type": "integer", "description": "व्यक्तियों की संख्या।"},
                    "name": {"type": "string", "description": "भक्त का पूरा नाम।"},
                    "phone": {"type": "string", "description": "10 अंकों का मोबाइल नंबर।"},
                    "city": {"type": "string", "description": "भक्त का शहर।"},
                    "notes": {"type": "string", "description": "वैकल्पिक विशेष विवरण (गोत्र/संकल्प/नोट)।"},
                },
                "required": ["seva_id", "date", "persons", "name", "phone", "city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_request_status",
            "description": "भक्त के मोबाइल नंबर से उनके पिछले सेवा अनुरोधों की स्थिति देखें।",
            "parameters": {
                "type": "object",
                "properties": {
                    "phone": {"type": "string", "description": "भक्त का मोबाइल नंबर।"},
                },
                "required": ["phone"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_callback",
            "description": "जब जानकारी सूची में न हो, भक्त पंडित जी से बात करना चाहें, या दो बार भ्रमित हों, तब टीम कॉलबैक दर्ज करें।",
            "parameters": {
                "type": "object",
                "properties": {
                    "phone": {"type": "string", "description": "भक्त का मोबाइल नंबर।"},
                    "name": {"type": "string", "description": "भक्त का नाम (यदि ज्ञात हो)।"},
                    "question_summary": {"type": "string", "description": "भक्त के प्रश्न का संक्षिप्त सार।"},
                    "reason": {"type": "string", "description": "कॉलबैक का कारण (जैसे: सूची से बाहर प्रश्न / पंडित जी से बात)।"},
                },
                "required": ["phone", "question_summary", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "end_call",
            "description": "भक्त को 'जय श्री महाकाल 🙏' कहकर कॉल समाप्त करें।",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


async def call_backend_tool(
    tool_name: str,
    args: dict[str, Any],
    call_id: str = "",
    use_http: bool = False,
) -> dict[str, Any]:
    """Execute tool via FastAPI HTTP endpoint (distributed mode) or directly in-process."""
    payload = dict(args)
    if call_id and tool_name in ("create_request", "create_callback"):
        payload.setdefault("call_id", call_id)

    if use_http:
        settings = get_settings()
        url = f"{settings.api_base_url.rstrip('/')}/tools/{tool_name}"
        headers = {"Content-Type": "application/json"}
        if settings.internal_tool_token:
            headers["X-Internal-Token"] = settings.internal_tool_token
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.is_success:
                    return resp.json()
                logger.error("HTTP tool %s returned %d: %s", tool_name, resp.status_code, resp.text[:200])
        except Exception as exc:
            logger.warning("HTTP tool %s failed; falling back to in-process execution: %s", tool_name, exc)

    return await execute_tool(tool_name, payload)


async def report_call_end(
    call_id: str,
    duration_sec: float,
    phone: str,
    language: str,
    topic: str,
    transcript: str,
    first_response_latency_ms: Optional[float] = None,
    latency_p50_ms: Optional[float] = None,
    latency_p90_ms: Optional[float] = None,
    interruptions: int = 0,
    repeats: int = 0,
    mid_call_hangup: bool = False,
    use_http: bool = False,
) -> dict[str, Any]:
    payload = {
        "call_id": call_id,
        "duration_sec": round(duration_sec, 2),
        "phone": phone,
        "language": language,
        "topic": topic,
        "transcript": transcript,
        "first_response_latency_ms": first_response_latency_ms,
        "latency_p50_ms": latency_p50_ms,
        "latency_p90_ms": latency_p90_ms,
        "interruptions": interruptions,
        "repeats": repeats,
        "mid_call_hangup": mid_call_hangup,
    }
    if use_http:
        settings = get_settings()
        url = f"{settings.api_base_url.rstrip('/')}/webhooks/call-end"
        headers = {"Content-Type": "application/json"}
        if settings.internal_tool_token:
            headers["X-Internal-Token"] = settings.internal_tool_token
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.is_success:
                    return resp.json()
        except Exception as exc:
            logger.warning("HTTP call-end webhook failed; logging in-process: %s", exc)

    from api.routes.webhooks import call_end_webhook
    from core.models import CallEndPayload

    return await call_end_webhook(CallEndPayload(**payload))
