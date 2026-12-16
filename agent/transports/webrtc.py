"""Browser WebRTC demo transport (Phase 3).

Provides a bare-minimum audio-only WebRTC endpoint (/offer + minimal mic page)
so anyone can speak in Hindi from a laptop directly into the Pipecat + Sarvam pipeline
without waiting for telephony KYC.
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from agent.pipeline import create_input_audio_filter, create_vad_analyzer, run_pipecat_session
from core.config import get_settings
from core.logging import setup_logging

logger = setup_logging("agent.transports.webrtc")

MINIMAL_WEBRTC_HTML = """<!doctype html>
<html lang="hi">
<head><meta charset="utf-8"><title>Mahakal Seva Sahayak — WebRTC Voice Demo</title></head>
<body style="font-family:sans-serif;max-width:520px;margin:40px auto;padding:16px">
  <h2>महाकाल सेवा सहायक — Voice Demo (WebRTC)</h2>
  <p>Caller Phone (for demo): <input id="phone" value="9826012345" /></p>
  <button id="startBtn">Start Call</button>
  <button id="stopBtn" disabled>Hang Up</button>
  <p id="status">Idle</p>
  <audio id="remoteAudio" autoplay></audio>
  <script>
    let pc = null, stream = null;
    const status = document.getElementById("status");
    document.getElementById("startBtn").onclick = async () => {
      status.textContent = "Connecting mic...";
      pc = new RTCPeerConnection({ iceServers: [{ urls: "stun:stun.l.google.com:19302" }] });
      pc.ontrack = (e) => { document.getElementById("remoteAudio").srcObject = e.streams[0]; };
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach(t => pc.addTrack(t, stream));
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      const res = await fetch("/offer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sdp: offer.sdp, type: offer.type, phone: document.getElementById("phone").value })
      });
      const ans = await res.json();
      await pc.setRemoteDescription(ans);
      status.textContent = "Connected — Speak in Hindi (e.g. 'भस्म आरती का समय बताइए')";
      document.getElementById("startBtn").disabled = true;
      document.getElementById("stopBtn").disabled = false;
    };
    document.getElementById("stopBtn").onclick = () => {
      if (pc) pc.close();
      if (stream) stream.getTracks().forEach(t => t.stop());
      status.textContent = "Call ended";
      document.getElementById("startBtn").disabled = false;
      document.getElementById("stopBtn").disabled = true;
    };
  </script>
</body>
</html>"""


def create_webrtc_app() -> FastAPI:
    app = FastAPI(title="Mahakal Seva Sahayak — WebRTC Voice Transport")
    active_pcs: set[Any] = set()

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        return MINIMAL_WEBRTC_HTML

    @app.post("/offer")
    async def offer(request: Request) -> JSONResponse:
        body = await request.json()
        caller_phone = str(body.get("phone") or "9826012345")

        try:
            from pipecat.transports.network.small_webrtc import SmallWebRTCTransport
            from pipecat.transports.network.webrtc_connection import SmallWebRTCConnection
            from pipecat.transports.base_transport import TransportParams
        except ImportError as exc:
            return JSONResponse(
                status_code=503,
                content={
                    "error": (
                        "Pipecat WebRTC extras not installed. Run: "
                        'pip install "pipecat-ai[sarvam,silero,webrtc]"'
                    ),
                    "detail": str(exc),
                },
            )

        settings = get_settings()
        conn = SmallWebRTCConnection(ice_servers=["stun:stun.l.google.com:19302"])
        await conn.initialize(sdp=body["sdp"], type=body["type"])
        active_pcs.add(conn)

        audio_filter = create_input_audio_filter()
        transport = SmallWebRTCTransport(
            webrtc_connection=conn,
            params=TransportParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                audio_in_sample_rate=settings.webrtc_sample_rate,
                audio_out_sample_rate=settings.webrtc_sample_rate,
                audio_in_filter=audio_filter,
                vad_enabled=True,
                vad_analyzer=create_vad_analyzer(),
            ),
        )

        async def _run() -> None:
            try:
                await run_pipecat_session(
                    transport,
                    caller_phone=caller_phone,
                    use_http_tools=True,
                    sample_rate=settings.webrtc_sample_rate,
                )
            finally:
                active_pcs.discard(conn)

        asyncio.create_task(_run())
        answer = conn.get_answer()
        return JSONResponse(content={"sdp": answer["sdp"], "type": answer["type"]})

    return app
