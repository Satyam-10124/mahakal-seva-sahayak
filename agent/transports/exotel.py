"""Exotel AgentStream Voicebot WebSocket transport (Phase 5 — India Production).

Exotel AgentStream streams 8kHz 16-bit Linear PCM audio wrapped in base64 JSON frames:
- Incoming: {"event": "start", "start": {"stream_sid", "call_sid", "from"}}
- Media:    {"event": "media", "media": {"payload": "<base64 pcm16 8khz>"}}
- Stop:     {"event": "stop"}
"""
from __future__ import annotations

import base64
import json

from fastapi import FastAPI, WebSocket

from agent.pipeline import create_input_audio_filter, create_vad_analyzer, run_pipecat_session
from core.config import get_settings
from core.logging import setup_logging

logger = setup_logging("agent.transports.exotel")


def _build_exotel_serializer(stream_sid: str, call_sid: str):
    """Use native Pipecat ExotelFrameSerializer when installed, else lightweight PCM16 serializer."""
    try:
        from pipecat.serializers.exotel import ExotelFrameSerializer

        return ExotelFrameSerializer(stream_sid=stream_sid, call_sid=call_sid)
    except ImportError:
        from pipecat.frames.frames import AudioRawFrame, Frame, InputAudioRawFrame, StartInterruptionFrame
        from pipecat.serializers.base_serializer import FrameSerializer, FrameSerializerType

        class FallbackExotelSerializer(FrameSerializer):
            @property
            def type(self) -> FrameSerializerType:
                return FrameSerializerType.TEXT

            async def serialize(self, frame: Frame) -> str | bytes | None:
                if isinstance(frame, AudioRawFrame):
                    payload = base64.b64encode(frame.audio).decode("ascii")
                    return json.dumps(
                        {"event": "media", "stream_sid": stream_sid, "media": {"payload": payload}}
                    )
                if isinstance(frame, StartInterruptionFrame):
                    return json.dumps({"event": "clear", "stream_sid": stream_sid})
                return None

            async def deserialize(self, data: str | bytes) -> Frame | None:
                msg = json.loads(data)
                if msg.get("event") == "media":
                    raw_pcm = base64.b64decode(msg["media"]["payload"])
                    return InputAudioRawFrame(audio=raw_pcm, num_channels=1, sample_rate=8000)
                return None

        return FallbackExotelSerializer()


def create_exotel_app() -> FastAPI:
    app = FastAPI(title="Mahakal Seva Sahayak — Exotel AgentStream Transport")

    @app.websocket("/ws/exotel")
    async def exotel_ws(websocket: WebSocket) -> None:
        await websocket.accept()
        stream_sid = ""
        call_sid = ""
        caller_phone = ""

        for _ in range(3):
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            if msg.get("event") == "start":
                start = msg.get("start", {})
                stream_sid = start.get("stream_sid", "") or start.get("streamSid", "")
                call_sid = start.get("call_sid", "") or start.get("callSid", "")
                caller_phone = start.get("from", "") or start.get("caller_id", "")
                break

        from pipecat.transports.network.fastapi_websocket import (
            FastAPIWebsocketParams,
            FastAPIWebsocketTransport,
        )

        settings = get_settings()
        transport = FastAPIWebsocketTransport(
            websocket=websocket,
            params=FastAPIWebsocketParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                audio_in_sample_rate=settings.telephony_sample_rate,
                audio_out_sample_rate=settings.telephony_sample_rate,
                audio_in_filter=create_input_audio_filter(),
                add_wav_header=False,
                vad_enabled=True,
                vad_analyzer=create_vad_analyzer(),
                serializer=_build_exotel_serializer(stream_sid, call_sid),
            ),
        )
        await run_pipecat_session(
            transport,
            caller_phone=caller_phone,
            call_id=call_sid or None,
            use_http_tools=True,
            sample_rate=settings.telephony_sample_rate,
        )

    return app
