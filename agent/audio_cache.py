"""Startup pre-cached Hindi TTS audio clips for instant zero-lag playback.

Pre-generates fixed lines (greeting, fillers during tool calls >300ms, backchannels,
silence prompt, repeat prompt, goodbye) via Sarvam Bulbul TTS at startup and caches
raw PCM/WAV files in ./data/audio_cache/.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Optional

import httpx

from core.config import get_settings
from core.logging import setup_logging

logger = setup_logging("agent.audio_cache")


def get_fixed_phrases() -> dict[str, str]:
    persona = get_settings().agent_persona_name
    return {
        "greeting": f"जय श्री महाकाल। मैं {persona}, पंडित जी के कार्यालय से बोल रही हूँ। बताइए, आपकी क्या सेवा करूँ?",
        "greeting_repeat": f"जय श्री महाकाल। फिर से स्वागत है जी। मैं {persona}, पंडित जी के कार्यालय से। बताइए, आज क्या सेवा करूँ?",
        "filler_wait": "एक सेकंड जी…",
        "filler_write": "जी, लिख रही हूँ…",
        "filler_check": "जी, अभी देख रही हूँ…",
        "backchannel_ji": "जी…",
        "backchannel_haan": "हाँ जी…",
        "repeat": "माफ़ कीजिए जी, थोड़ा फिर से बोलिए?",
        "silence": "जी, आप लाइन पर हैं?",
        "trouble": "अभी थोड़ी दिक्कत है, हमारी टीम आपको कॉल करेगी।",
        "goodbye": "जय श्री महाकाल।",
    }


class AudioClipCache:
    """Disk + in-memory cache of pre-recorded Sarvam Bulbul audio clips."""

    def __init__(self, cache_dir: str = "./data/audio_cache") -> None:
        self.cache_dir = Path(cache_dir)
        self._memory: dict[str, bytes] = {}

    def _clip_path(self, key: str, sample_rate: int) -> Path:
        s = get_settings()
        safe_speaker = s.tts_speaker.replace("/", "_")
        return self.cache_dir / f"{key}_{safe_speaker}_{sample_rate}.wav"

    async def warm_cache(self, sample_rate: int = 8000) -> dict[str, bool]:
        """Pre-synthesize all fixed lines once at startup (skips clips already on disk)."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        settings = get_settings()
        phrases = get_fixed_phrases()
        results: dict[str, bool] = {}

        for key, text in phrases.items():
            path = self._clip_path(key, sample_rate)
            if path.exists() and path.stat().st_size > 44:
                self._memory[f"{key}:{sample_rate}"] = path.read_bytes()
                results[key] = True
                continue

            if not settings.sarvam_api_key:
                results[key] = False
                continue

            audio = await self._synthesize_sarvam(text, sample_rate)
            if audio:
                path.write_bytes(audio)
                self._memory[f"{key}:{sample_rate}"] = audio
                results[key] = True
            else:
                results[key] = False
                # Stop hammering API if quota is exhausted
                break

        cached_ok = sum(1 for v in results.values() if v)
        logger.info("Audio clip cache warmed: %d/%d clips ready (%dHz)", cached_ok, len(phrases), sample_rate)
        return results

    async def _synthesize_sarvam(self, text: str, sample_rate: int) -> Optional[bytes]:
        settings = get_settings()
        payload = {
            "inputs": [text],
            "target_language_code": "hi-IN",
            "speaker": settings.tts_speaker,
            "model": settings.sarvam_tts_model,
            "pace": settings.tts_pace,
            "speech_sample_rate": sample_rate,
            "enable_preprocessing": True,
        }
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.post(
                    "https://api.sarvam.ai/text-to-speech",
                    headers={
                        "api-subscription-key": settings.sarvam_api_key,
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                if not resp.is_success:
                    logger.warning("Sarvam TTS cache synth returned HTTP %d: %s", resp.status_code, resp.text[:160])
                    return None
                audios = resp.json().get("audios") or []
                if audios:
                    return base64.b64decode(audios[0])
        except Exception as exc:
            logger.warning("Sarvam TTS cache synth failed: %s", exc)
        return None

    def get_clip(self, key: str, sample_rate: int = 8000) -> Optional[bytes]:
        mem_key = f"{key}:{sample_rate}"
        if mem_key in self._memory:
            return self._memory[mem_key]
        path = self._clip_path(key, sample_rate)
        if path.exists():
            data = path.read_bytes()
            self._memory[mem_key] = data
            return data
        return None

    def get_phrase_text(self, key: str) -> str:
        return get_fixed_phrases().get(key, "")


_audio_cache: Optional[AudioClipCache] = None


def get_audio_cache() -> AudioClipCache:
    global _audio_cache
    if _audio_cache is None:
        _audio_cache = AudioClipCache()
    return _audio_cache
