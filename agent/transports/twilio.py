"""Twilio Media Streams transport (Phase 5 — Phone Demo)."""
from __future__ import annotations

import json

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import Response

from agent.pipeline import create_input_audio_filter, create_vad_analyzer, run_pipecat_session
from core.config import get_settings
from core.logging import setup_logging

logger = setup_logging("agent.transports.twilio")


def create_twilio_app() -> FastAPI:
    app = FastAPI(title="Mahakal Seva Sahayak — Twilio Voice Transport")

    @app.post("/twiml")
    async def twiml_webhook(request: Request) -> Response:
        """Return TwiML instructing Twilio to open a bidirectional Media Stream WebSocket."""
        host = request.headers.get("host", "localhost:8001")
        scheme = "wss" if request.url.scheme == "https" else "ws"
        form = await request.form()
        caller = str(form.get("From") or "")
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="{scheme}://{host}/ws/twilio">
      <Parameter name="caller_phone" value="{caller}" />
    </Stream>
  </Connect>
</Response>"""
        return Response(content=xml, media_type="application/xml")

    @app.websocket("/ws/twilio")
    async def twilio_ws(websocket: WebSocket) -> None:
        await websocket.accept()
        # Read initial Twilio 'connected' + 'start' events to get streamSid & caller
        stream_sid = ""
        call_sid = ""
        caller_phone = ""
        for _ in range(3):
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            ev = msg.get("event")
            if ev == "start":
                start = msg.get("start", {})
                stream_sid = start.get("streamSid", "")
                call_sid = start.get("callSid", "")
                caller_phone = start.get("customParameters", {}).get("caller_phone", "")
                break

        from pipecat.serializers.twilio import TwilioFrameSerializer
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
                serializer=TwilioFrameSerializer(stream_sid=stream_sid),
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
