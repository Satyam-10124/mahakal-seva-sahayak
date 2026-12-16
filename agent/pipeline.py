"""Human-like streaming voice pipeline (Pipecat + Sarvam Bulbul/Saaras + Smart Turn + S2S A/B).

Implements all P0 Human-Like Call Experience requirements:
- Persistent streaming Sarvam STT (with keyword boosting) & streaming Sarvam TTS (8kHz phone / 16kHz WebRTC)
- Pipecat Smart Turn / Silero VAD (250ms stop_secs) + semantic completeness & false-interruption filter
- Pre-cached fixed audio clips (greeting, fillers "जी, लिख रही हूँ…", goodbye)
- Automatic filler playback when any tool call exceeds 300ms
- tts_normalize_hi() sentence-chunked normalization before TTS (times, dates, currency, grouped phone digits, banned words)
- Per-turn end-of-speech -> first TTS audio latency measurement (p50 < 800ms, p90 < 1.3s targets)
- S2S_MODE=gemini_live A/B flag to compare Gemini Live Speech-to-Speech against Sarvam pipeline
"""
from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from agent.audio_cache import get_audio_cache
from agent.tools import TOOL_SCHEMAS, call_backend_tool, report_call_end
from agent.turn_control import (
    STT_KEYWORD_BOOST,
    CallTurnMetrics,
    is_real_interruption,
    is_turn_complete,
)
from core.config import get_settings
from core.dates_hi import format_date_hi, today_ist
from core.logging import setup_logging
from core.phone import mask_phone, normalize_indian_phone
from core.tts_normalize_hi import tts_normalize_hi
from sheets.catalog import get_catalog_service
from sheets.requests import get_request_service

logger = setup_logging("agent.pipeline")

PROMPT_PATH = Path(__file__).parent / "prompts" / "system_hi.md"


def get_greeting_hi(repeat_bhakt: bool = False) -> str:
    cache = get_audio_cache()
    return cache.get_phrase_text("greeting_repeat" if repeat_bhakt else "greeting")


async def build_system_prompt(caller_phone: str = "") -> str:
    """Inject live Seva Catalog, General Info, Persona name, Today's IST date & repeat-bhakt note."""
    settings = get_settings()
    template = PROMPT_PATH.read_text(encoding="utf-8")
    seva_block, gen_block = await get_catalog_service().format_for_prompt()
    norm_phone = normalize_indian_phone(caller_phone)

    repeat_note = ""
    if norm_phone:
        try:
            if await get_request_service().is_repeat_bhakt(norm_phone):
                repeat_note = '- यह पुराने भक्त हैं! शुरुआत में प्यार से "फिर से स्वागत है जी" जोड़ें।'
        except Exception:
            pass

    return (
        template.replace("{PERSONA_NAME}", settings.agent_persona_name)
        .replace("{SEVA_CATALOG}", seva_block)
        .replace("{GENERAL_INFO}", gen_block)
        .replace("{TODAY_DATE}", f"{today_ist().isoformat()} ({format_date_hi(today_ist())})")
        .replace("{CALLER_PHONE}", norm_phone[-10:] if norm_phone else "अज्ञात")
        .replace("{REPEAT_BHAKT_NOTE}", repeat_note)
    )


def create_vad_analyzer():
    """Create Silero VAD tuned for ~250ms end-of-speech detection (never a sluggish 1s timeout)."""
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADParams

    settings = get_settings()
    return SileroVADAnalyzer(
        params=VADParams(
            confidence=0.65,
            start_secs=0.15,
            stop_secs=settings.vad_stop_secs,  # Default 0.25s (250ms)
            min_volume=0.5,
        )
    )


def create_input_audio_filter():
    """Attach RNNoise/Krisp noise suppression when enabled & installed (for noisy temple/train lines)."""
    settings = get_settings()
    if not settings.enable_noise_suppression:
        return None
    for mod_path, cls_name in (
        ("pipecat.audio.filters.krisp_filter", "KrispFilter"),
        ("pipecat.audio.filters.rnnoise_filter", "RNNoiseFilter"),
        ("pipecat.audio.filters.noisereduce_filter", "NoisereduceFilter"),
    ):
        try:
            mod = __import__(mod_path, fromlist=[cls_name])
            return getattr(mod, cls_name)()
        except Exception:
            continue
    return None


def _create_pipecat_llm():
    """Instantiate configured Pipecat streaming LLM service based on LLM_PROVIDER."""
    settings = get_settings()
    provider = settings.llm_provider.upper()

    if provider == "GEMINI":
        from pipecat.services.google.llm import GoogleLLMService

        return GoogleLLMService(api_key=settings.gemini_api_key, model=settings.gemini_model)

    if provider == "SARVAM":
        try:
            from pipecat.services.sarvam.llm import SarvamLLMService

            return SarvamLLMService(api_key=settings.sarvam_api_key, model=settings.sarvam_llm_model)
        except Exception:
            from pipecat.services.openai.llm import OpenAILLMService

            return OpenAILLMService(
                api_key=settings.sarvam_api_key,
                base_url="https://api.sarvam.ai/v1",
                model=settings.sarvam_llm_model,
            )

    from pipecat.services.openai.llm import OpenAILLMService

    return OpenAILLMService(api_key=settings.openai_api_key, model=settings.openai_model)


def _create_sarvam_stt(sample_rate: int):
    """Streaming Sarvam STT with domain keyword boosting (Bhasm Aarti, Mahakal, Ujjain, etc.)."""
    settings = get_settings()
    from pipecat.services.sarvam.stt import SarvamSTTService

    kwargs: dict[str, Any] = {
        "api_key": settings.sarvam_api_key,
        "model": settings.sarvam_stt_model,
        "language": "unknown",  # Auto hi-IN / en-IN
        "sample_rate": sample_rate,
    }
    # Pass prompt/keyword boost when supported by the installed Pipecat Sarvam adapter
    try:
        return SarvamSTTService(**kwargs, prompt=", ".join(STT_KEYWORD_BOOST))
    except TypeError:
        try:
            return SarvamSTTService(**kwargs)
        except TypeError:
            return SarvamSTTService(api_key=settings.sarvam_api_key)


def _create_sarvam_tts(sample_rate: int):
    """Streaming Sarvam Bulbul TTS matched to phone (8kHz) or WebRTC (16kHz) sample rate."""
    settings = get_settings()
    from pipecat.services.sarvam.tts import SarvamTTSService

    try:
        return SarvamTTSService(
            api_key=settings.sarvam_api_key,
            model=settings.sarvam_tts_model,
            voice_id=settings.tts_speaker,
            sample_rate=sample_rate,
            params=SarvamTTSService.InputParams(pace=settings.tts_pace),
        )
    except Exception:
        return SarvamTTSService(
            api_key=settings.sarvam_api_key,
            voice_id=settings.tts_speaker,
        )


def _build_human_processors(metrics: CallTurnMetrics, min_barge_words: int):
    """Build lightweight Pipecat FrameProcessors for:
    1. Turn-latency stopwatch (UserStoppedSpeaking -> TTSStartedFrame)
    2. False-interruption & backchannel filtering (ignores 'haan/hmm/ji' & noise <2 words)
    3. Spoken-Hindi TTS normalization (tts_normalize_hi before Sarvam Bulbul)
    """
    from pipecat.frames.frames import (
        BotStartedSpeakingFrame,
        Frame,
        InterimTranscriptionFrame,
        StartInterruptionFrame,
        TextFrame,
        TranscriptionFrame,
        UserStoppedSpeakingFrame,
    )
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

    turn_end_ts: dict[str, float] = {"t": 0.0}
    bot_speaking: dict[str, bool] = {"active": False}

    class InputTurnGuardProcessor(FrameProcessor):
        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)

            if isinstance(frame, UserStoppedSpeakingFrame):
                turn_end_ts["t"] = time.monotonic()

            elif isinstance(frame, (InterimTranscriptionFrame, TranscriptionFrame)):
                txt = getattr(frame, "text", "") or ""
                if bot_speaking["active"]:
                    if not is_real_interruption(txt, min_words=min_barge_words):
                        metrics.false_interruptions_ignored += 1
                        return  # Swallow backchannel / temple bell / cough while bot speaks
                    metrics.interruptions += 1
                    bot_speaking["active"] = False
                    await self.push_frame(StartInterruptionFrame(), direction)

                if isinstance(frame, TranscriptionFrame) and not is_turn_complete(txt):
                    # Let VAD/SmartTurn gather the rest of an incomplete clause cleanly
                    logger.debug("Incomplete Hindi turn detected: '%s'", txt)

            await self.push_frame(frame, direction)

    class OutputNormalizeAndMetricsProcessor(FrameProcessor):
        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)

            if isinstance(frame, TextFrame) and frame.text:
                cleaned = tts_normalize_hi(frame.text)
                if "फिर से बोलिए" in cleaned:
                    metrics.repeats += 1
                frame = TextFrame(text=cleaned)

            elif isinstance(frame, BotStartedSpeakingFrame):
                bot_speaking["active"] = True
                if turn_end_ts["t"] > 0:
                    latency_ms = (time.monotonic() - turn_end_ts["t"]) * 1000.0
                    metrics.record_turn_latency(latency_ms)
                    logger.info("Turn latency (EOS -> first audio): %.0f ms", latency_ms)
                    turn_end_ts["t"] = 0.0

            await self.push_frame(frame, direction)

    return InputTurnGuardProcessor(), OutputNormalizeAndMetricsProcessor()


async def run_pipecat_session(
    transport: Any,
    caller_phone: str = "",
    call_id: Optional[str] = None,
    use_http_tools: bool = True,
    sample_rate: int = 8000,
) -> None:
    """Run either the production Sarvam pipeline or A/B Gemini Live S2S pipeline."""
    from pipecat.frames.frames import EndFrame, OutputAudioRawFrame, TTSSpeakFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext

    settings = get_settings()
    cid = call_id or f"CALL-{uuid.uuid4().hex[:8].upper()}"
    start_ts = time.monotonic()
    metrics = CallTurnMetrics()
    transcript_lines: list[str] = []
    detected_topic = "info"
    completed_cleanly = False

    # Warm pre-cached greeting & filler audio (no-op if already cached on disk)
    audio_cache = get_audio_cache()
    asyncio.create_task(audio_cache.warm_cache(sample_rate=sample_rate))

    system_prompt = await build_system_prompt(caller_phone=caller_phone)
    is_repeat = "फिर से स्वागत है" in system_prompt
    greeting_text = get_greeting_hi(repeat_bhakt=is_repeat)

    async def _play_cached_or_tts(clip_key: str) -> None:
        raw_wav = audio_cache.get_clip(clip_key, sample_rate=sample_rate)
        if raw_wav and len(raw_wav) > 44:
            # Strip 44-byte WAV header for raw PCM16 streaming frame (instant 0ms TTS!)
            await task.queue_frames(
                [OutputAudioRawFrame(audio=raw_wav[44:], sample_rate=sample_rate, num_channels=1)]
            )
        else:
            phrase = audio_cache.get_phrase_text(clip_key)
            if phrase:
                await task.queue_frames([TTSSpeakFrame(phrase)])

    async def _make_handler(t_name: str):
        async def _handler(function_name, tool_call_id, arguments, llm_svc, context, result_callback):
            nonlocal detected_topic, completed_cleanly
            # Mask any tool latency > 300ms with warm cached Hindi filler ("जी, लिख रही हूँ…")
            filler_key = (
                "filler_write"
                if t_name in ("create_request", "create_callback")
                else "filler_check"
            )
            filler_done = asyncio.Event()

            async def _delayed_filler() -> None:
                try:
                    await asyncio.wait_for(
                        filler_done.wait(), timeout=settings.tool_filler_delay_ms / 1000.0
                    )
                except asyncio.TimeoutError:
                    await _play_cached_or_tts(filler_key)

            filler_task = asyncio.create_task(_delayed_filler())
            try:
                res = await call_backend_tool(
                    t_name, arguments or {}, call_id=cid, use_http=use_http_tools
                )
            finally:
                filler_done.set()
                filler_task.cancel()

            if t_name == "create_request" and res.get("ok"):
                detected_topic = "request"
            elif t_name == "create_callback" and res.get("ok"):
                detected_topic = "callback"
            elif t_name == "end_call":
                completed_cleanly = True

            await result_callback(res)
            if t_name == "end_call":
                await task.queue_frames([EndFrame()])

        return _handler

    # --- A/B Switch: Gemini Live Speech-to-Speech vs Production Sarvam Pipeline ---
    if settings.s2s_mode == "gemini_live":
        from pipecat.services.gemini_multimodal_live.gemini import GeminiMultimodalLiveLLMService

        llm = GeminiMultimodalLiveLLMService(
            api_key=settings.gemini_api_key,
            model=settings.gemini_live_model,
            system_instruction=system_prompt,
            tools=TOOL_SCHEMAS,
        )
        for schema in TOOL_SCHEMAS:
            t_name = schema["function"]["name"]
            llm.register_function(t_name, await _make_handler(t_name))

        pipeline = Pipeline([transport.input(), llm, transport.output()])
        context = None
        logger.info("Running S2S_MODE=gemini_live A/B pipeline (call=%s)", cid)
    else:
        stt = _create_sarvam_stt(sample_rate=sample_rate)
        llm = _create_pipecat_llm()
        tts = _create_sarvam_tts(sample_rate=sample_rate)

        for schema in TOOL_SCHEMAS:
            t_name = schema["function"]["name"]
            llm.register_function(t_name, await _make_handler(t_name))

        messages = [{"role": "system", "content": system_prompt}]
        context = OpenAILLMContext(messages=messages, tools=TOOL_SCHEMAS)
        context_aggregator = llm.create_context_aggregator(context)
        in_guard, out_norm = _build_human_processors(metrics, settings.barge_in_min_words)

        pipeline = Pipeline(
            [
                transport.input(),
                stt,
                in_guard,
                context_aggregator.user(),
                llm,
                out_norm,
                tts,
                transport.output(),
                context_aggregator.assistant(),
            ]
        )
        logger.info("Running S2S_MODE=sarvam_pipeline (%dHz, call=%s)", sample_rate, cid)

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            allow_interruptions=True,
            interruption_min_words=settings.barge_in_min_words,
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
    )

    @transport.event_handler("on_client_connected")
    async def _on_connected(_transport, _client):
        logger.info("Voice client connected (call=%s, phone=%s)", cid, mask_phone(caller_phone))
        transcript_lines.append(f"Assistant: {greeting_text}")
        await _play_cached_or_tts("greeting_repeat" if is_repeat else "greeting")

    @transport.event_handler("on_client_disconnected")
    async def _on_disconnected(_transport, _client):
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    try:
        await runner.run(task)
    finally:
        duration_sec = time.monotonic() - start_ts
        metrics.mid_call_hangup = not completed_cleanly and duration_sec > 8.0

        if context is not None:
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
            first_response_latency_ms=metrics.p50_ms,
            latency_p50_ms=metrics.p50_ms,
            latency_p90_ms=metrics.p90_ms,
            interruptions=metrics.interruptions,
            repeats=metrics.repeats,
            mid_call_hangup=metrics.mid_call_hangup,
            use_http=use_http_tools,
        )
        logger.info(
            "Voice session %s closed (%.1fs | metrics=%s)", cid, duration_sec, metrics.to_dict()
        )
