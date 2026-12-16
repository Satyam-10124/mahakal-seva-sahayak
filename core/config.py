from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Voice AI (Sarvam + Human-Like Tuning)
    sarvam_api_key: str = Field(default="", alias="SARVAM_API_KEY")
    sarvam_stt_model: str = Field(default="saaras:v4", alias="SARVAM_STT_MODEL")
    sarvam_tts_model: str = Field(default="bulbul:v3", alias="SARVAM_TTS_MODEL")
    sarvam_llm_model: str = Field(default="sarvam-105b", alias="SARVAM_LLM_MODEL")
    tts_speaker: str = Field(default="priya", alias="TTS_SPEAKER")
    tts_pace: float = Field(default=0.9, alias="TTS_PACE")
    tts_pace_elderly: float = Field(default=0.8, alias="TTS_PACE_ELDERLY")
    agent_persona_name: str = Field(default="गौरी", alias="AGENT_PERSONA_NAME")

    # Voice Pipeline Mode & Human-Like P0 Controls
    s2s_mode: Literal["sarvam_pipeline", "gemini_live"] = Field(
        default="sarvam_pipeline", alias="S2S_MODE"
    )
    vad_stop_secs: float = Field(default=0.25, alias="VAD_STOP_SECS")
    barge_in_min_words: int = Field(default=2, alias="BARGE_IN_MIN_WORDS")
    tool_filler_delay_ms: int = Field(default=300, alias="TOOL_FILLER_DELAY_MS")
    enable_noise_suppression: bool = Field(default=True, alias="ENABLE_NOISE_SUPPRESSION")
    telephony_sample_rate: int = Field(default=8000, alias="TELEPHONY_SAMPLE_RATE")
    webrtc_sample_rate: int = Field(default=16000, alias="WEBRTC_SAMPLE_RATE")

    # LLM Provider
    llm_provider: Literal["GEMINI", "SARVAM", "OPENAI"] = Field(
        default="GEMINI", alias="LLM_PROVIDER"
    )
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-2.5-flash", alias="GEMINI_MODEL")
    gemini_live_model: str = Field(
        default="models/gemini-2.5-flash-native-audio-preview-12-2025",
        alias="GEMINI_LIVE_MODEL",
    )
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")

    # Google Sheets
    google_creds_json: str = Field(default="./creds/sa.json", alias="GOOGLE_CREDS_JSON")
    sheet_id: str = Field(default="", alias="SHEET_ID")
    catalog_cache_ttl_sec: int = Field(default=300, alias="CATALOG_CACHE_TTL_SEC")

    # Notifications
    notify_channel: Literal["whatsapp", "telegram"] = Field(
        default="whatsapp", alias="NOTIFY_CHANNEL"
    )
    whatsapp_token: str = Field(default="", alias="WHATSAPP_TOKEN")
    whatsapp_phone_id: str = Field(default="", alias="WHATSAPP_PHONE_ID")
    team_numbers: str = Field(default="", alias="TEAM_NUMBERS")
    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = Field(default="", alias="TELEGRAM_CHAT_ID")

    # Telephony
    twilio_account_sid: str = Field(default="", alias="TWILIO_ACCOUNT_SID")
    twilio_auth_token: str = Field(default="", alias="TWILIO_AUTH_TOKEN")
    exotel_sid: str = Field(default="", alias="EXOTEL_SID")
    exotel_token: str = Field(default="", alias="EXOTEL_TOKEN")
    exotel_app_id: str = Field(default="", alias="EXOTEL_APP_ID")

    # Security & Internal API
    apps_script_secret: str = Field(default="", alias="APPS_SCRIPT_SECRET")
    internal_tool_token: str = Field(default="", alias="INTERNAL_TOOL_TOKEN")
    api_base_url: str = Field(default="http://127.0.0.1:8000", alias="API_BASE_URL")

    # Cost Rates (INR / min)
    telephony_rate: float = Field(default=0.8, alias="TELEPHONY_RATE")
    stt_rate: float = Field(default=0.5, alias="STT_RATE")
    tts_rate: float = Field(default=0.4, alias="TTS_RATE")
    llm_rate: float = Field(default=0.1, alias="LLM_RATE")

    # Runtime
    sqlite_path: str = Field(default="./data/seva_sahayak.db", alias="SQLITE_PATH")
    demo: int = Field(default=1, alias="DEMO")
    tz: str = Field(default="Asia/Kolkata", alias="TZ")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")
    agent_port: int = Field(default=8001, alias="AGENT_PORT")

    @property
    def team_number_list(self) -> list[str]:
        return [n.strip() for n in self.team_numbers.split(",") if n.strip()]

    @property
    def is_demo(self) -> bool:
        return self.demo == 1


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
