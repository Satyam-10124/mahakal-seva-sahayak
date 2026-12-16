from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from agent.tools import TOOL_SCHEMAS, call_backend_tool, report_call_end
from core.config import get_settings
from core.dates_hi import format_date_hi, today_ist
from core.logging import setup_logging
from core.phone import mask_phone, normalize_indian_phone
from sheets.catalog import get_catalog_service
from sheets.requests import get_request_service

logger = setup_logging("agent.pipeline")

PROMPT_PATH = Path(__file__).parent / "prompts" / "system_hi.md"

GREETING_HI = (
    "जय श्री महाकाल 🙏 पंडित जी के सेवा कार्यालय में आपका स्वागत है। "
    "बताइए, मैं आपकी क्या सहायता करूँ?"
)


async def build_system_prompt(caller_phone: str = "") -> str:
    """Inject live Seva Catalog, General Info, Today's IST date, and repeat-bhakt greeting."""
    template = PROMPT_PATH.read_text(encoding="utf-8")
    seva_block, gen_block = await get_catalog_service().format_for_prompt()
    norm_phone = normalize_indian_phone(caller_phone)

    repeat_note = ""
    if norm_phone:
        try:
            if await get_request_service().is_repeat_bhakt(norm_phone):
                repeat_note = (
                    '- यह पुराने भक्त हैं! अभिवादन में विनम्रता से "फिर से स्वागत है" जोड़ें।'
                )
        except Exception:
            pass

    return (
        template.replace("{SEVA_CATALOG}", seva_block)
        .replace("{GENERAL_INFO}", gen_block)
        .replace("{TODAY_DATE}", f"{today_ist().isoformat()} ({format_date_hi(today_ist())})")
        .replace("{CALLER_PHONE}", norm_phone[-10:] if norm_phone else "अज्ञात")
        .replace("{REPEAT_BHAKT_NOTE}", repeat_note)
    )


def _create_pipecat_llm():
    """Instantiate configured Pipecat LLM service based on LLM_PROVIDER env var."""
    settings = get_settings()
    provider = settings.llm_provider.upper()

    if provider == "GEMINI":
        from pipecat.services.google.llm import GoogleLLMService

        return GoogleLLMService(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
        )

    if provider == "SARVAM":
        try:
            from pipecat.services.sarvam.llm import SarvamLLMService

            return SarvamLLMService(
                api_key=settings.sarvam_api_key,
                model=settings.sarvam_llm_model,
            )
        except Exception:
            from pipecat.services.openai.llm import OpenAILLMService

            return OpenAILLMService(
                api_key=settings.sarvam_api_key,
                base_url="https://api.sarvam.ai/v1",
                model=settings.sarvam_llm_model,
            )

    from pipecat.services.openai.llm import OpenAILLMService

    return OpenAILLMService(
        api_key=settings.openai_api_key,
        model=settings.openai_model,
    )


def _create_sarvam_stt():
    settings = get_settings()
    from pipecat.services.sarvam.stt import SarvamSTTService

    try:
        return SarvamSTTService(
            api_key=settings.sarvam_api_key,
            model=settings.sarvam_stt_model,
            language="unknown",  # Auto-detect hi-IN / en-IN
        )
    except TypeError:
        return SarvamSTTService(api_key=settings.sarvam_api_key)


def _create_sarvam_tts():
    settings = get_settings()
    from pipecat.services.sarvam.tts import SarvamTTSService

    try:
        return SarvamTTSService(
            api_key=settings.sarvam_api_key,
            model=settings.sarvam_tts_model,
            voice_id=settings.tts_speaker,
            params=SarvamTTSService.InputParams(pace=settings.tts_pace),
        )
    except Exception:
        return SarvamTTSService(
            api_key=settings.sarvam_api_key,
            voice_id=settings.tts_speaker,
        )


async def run_pipecat_session(
    transport: Any,
    caller_phone: str = "",
    call_id: Optional[str] = None,
    use_http_tools: bool = True,
) -> None:
    """Assemble and run a full streaming Pipecat voice pipeline on any transport (WebRTC/Twilio/Exotel)."""
    from pipecat.frames.frames import EndFrame, LLMMessagesFrame, TTSSpeakFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext

    cid = call_id or f"CALL-{uuid.uuid4().hex[:8].upper()}"
    start_ts = time.monotonic()
    transcript_lines: list[str] = []
    detected_topic = "info"
    first_latency_ms: Optional[float] = None

    system_prompt = await build_system_prompt(caller_phone=caller_phone)
    stt = _create_sarvam_stt()
    llm = _create_pipecat_llm()
    tts = _create_sarvam_tts()

    # Register all 6 backend tools with Pipecat LLM
    async def _make_handler(t_name: str):
        async def _handler(function_name, tool_call_id, arguments, llm_svc, context, result_callback):
            nonlocal detected_topic
            t0 = time.monotonic()
            res = await call_backend_tool(
                t_name, arguments or {}, call_id=cid, use_http=use_http_tools
            )
            if t_name == "create_request" and res.get("ok"):
                detected_topic = "request"
            elif t_name == "create_callback" and res.get("ok"):
                detected_topic = "callback"
            logger.info(
                "Voice tool %s completed in %.0fms (call=%s)",
                t_name,
                (time.monotonic() - t0) * 1000,
                cid,
            )
            await result_callback(res)
            if t_name == "end_call":
                await task.queue_frames([EndFrame()])

        return _handler

    for schema in TOOL_SCHEMAS:
        t_name = schema["function"]["name"]
        llm.register_function(t_name, await _make_handler(t_name))

    messages = [{"role": "system", "content": system_prompt}]
    context = OpenAILLMContext(messages=messages, tools=TOOL_SCHEMAS)
    context_aggregator = llm.create_context_aggregator(context)

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            context_aggregator.user(),
            llm,
            tts,
            transport.output(),
            context_aggregator.assistant(),
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            allow_interruptions=True,
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
    )

    @transport.event_handler("on_client_connected")
    async def _on_connected(_transport, _client):
        logger.info("Voice client connected (call=%s, phone=%s)", cid, mask_phone(caller_phone))
        transcript_lines.append(f"Assistant: {GREETING_HI}")
        await task.queue_frames([TTSSpeakFrame(GREETING_HI)])

    @transport.event_handler("on_client_disconnected")
    async def _on_disconnected(_transport, _client):
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    try:
        await runner.run(task)
    finally:
        duration_sec = time.monotonic() - start_ts
        # Collect final transcript from LLM context
        for m in context.get_messages():
            role = m.get("role")
            content = m.get("content")
            if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                transcript_lines.append(f"{role.capitalize()}: {content.strip()}")
        await report_call_end(
            call_id=cid,
            duration_sec=duration_sec,
            phone=caller_phone,
            language="hi-IN",
            topic=detected_topic,
            transcript="\n".join(transcript_lines),
            first_response_latency_ms=first_latency_ms,
            use_http=use_http_tools,
        )
        logger.info("Voice session %s closed (%.1fs)", cid, duration_sec)
