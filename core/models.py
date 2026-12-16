from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

RequestStatus = Literal["लंबित", "पक्का", "रद्द", "कॉलबैक", "पूर्ण"]
CallbackStatus = Literal["लंबित", "हो गया"]
CallTopic = Literal["info", "request", "callback", "other"]


class SevaCatalogItem(BaseModel):
    seva_id: str
    seva_name: str
    timing: str
    duration: str
    dakshina: str = "—"
    daily_limit: int = 50
    advance_days: int = 30
    documents: str = "आधार कार्ड"
    dress_code: str = "साधारण पारंपरिक वस्त्र"
    rules: str = ""
    active: bool = True

    def to_sheet_row(self) -> list[str | int]:
        return [
            self.seva_id,
            self.seva_name,
            self.timing,
            self.duration,
            self.dakshina,
            self.daily_limit,
            self.advance_days,
            self.documents,
            self.dress_code,
            self.rules,
            "Y" if self.active else "N",
        ]


class GeneralInfoItem(BaseModel):
    topic: str
    details: str

    def to_sheet_row(self) -> list[str]:
        return [self.topic, self.details]


class AvailabilityResult(BaseModel):
    available: bool
    seva_id: str
    seva_name: str = ""
    date_iso: str
    remaining: int = 0
    daily_limit: int = 0
    reason: str = ""


class SevaRequestCreate(BaseModel):
    seva_id: str
    date: str  # ISO YYYY-MM-DD or Hindi natural date
    persons: int = Field(ge=1, le=50)
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=10, max_length=20)
    city: str = Field(default="उज्जैन", max_length=100)
    notes: str = Field(default="", max_length=500)
    call_id: str = Field(default="")


class SevaRequestRecord(BaseModel):
    request_id: str
    created_at: str
    name: str
    phone: str
    city: str
    seva_id: str
    seva_name: str
    date_iso: str
    persons: int
    notes: str = ""
    urgency: str = "बाद में"  # आज / कल / बाद में
    local_or_outstation: str = "बाहरी"  # स्थानीय / बाहरी
    repeat_bhakt: bool = False
    status: RequestStatus = "लंबित"
    remarks: str = ""
    call_id: str = ""

    def to_sheet_row(self) -> list[str | int]:
        return [
            self.request_id,
            self.created_at,
            self.name,
            self.phone,
            self.city,
            self.seva_name,
            self.date_iso,
            self.persons,
            self.notes,
            self.urgency,
            self.local_or_outstation,
            "Y" if self.repeat_bhakt else "N",
            self.status,
            self.remarks,
            self.call_id,
        ]


class CallbackCreate(BaseModel):
    phone: str = Field(min_length=10, max_length=20)
    name: str = Field(default="")
    question_summary: str = Field(min_length=2, max_length=500)
    reason: str = Field(default="अतिरिक्त जानकारी आवश्यक", max_length=200)
    call_id: str = Field(default="")


class CallbackRecord(BaseModel):
    callback_id: str
    created_at: str
    phone: str
    name: str = ""
    question_summary: str
    reason: str
    status: CallbackStatus = "लंबित"
    call_id: str = ""

    def to_sheet_row(self) -> list[str]:
        return [
            self.callback_id,
            self.created_at,
            self.phone,
            self.name,
            self.question_summary,
            self.reason,
            self.status,
            self.call_id,
        ]


class CallEndPayload(BaseModel):
    call_id: str
    started_at: Optional[str] = None
    duration_sec: float = Field(ge=0)
    phone: str = ""
    language: str = "hi-IN"
    topic: CallTopic = "info"
    transcript: str = ""
    summary: Optional[str] = None
    first_response_latency_ms: Optional[float] = None
    latency_p50_ms: Optional[float] = None
    latency_p90_ms: Optional[float] = None
    interruptions: int = 0
    repeats: int = 0
    mid_call_hangup: bool = False


class CallLogRecord(BaseModel):
    call_id: str
    started_at: str
    duration_sec: int
    phone: str
    language: str = "hi-IN"
    topic: CallTopic = "info"
    summary: str = ""
    estimated_cost_inr: float = 0.0
    latency_p50_ms: Optional[float] = None
    latency_p90_ms: Optional[float] = None
    interruptions: int = 0
    repeats: int = 0
    mid_call_hangup: bool = False

    def to_sheet_row(self) -> list[str | int | float]:
        return [
            self.call_id,
            self.started_at,
            self.duration_sec,
            self.phone,
            self.language,
            self.topic,
            self.summary,
            round(self.estimated_cost_inr, 2),
            round(self.latency_p50_ms, 1) if self.latency_p50_ms is not None else "",
            round(self.latency_p90_ms, 1) if self.latency_p90_ms is not None else "",
            self.interruptions,
            self.repeats,
            "Y" if self.mid_call_hangup else "N",
        ]


class StatusChangeWebhook(BaseModel):
    request_id: str
    name: str = ""
    phone: str
    seva_name: str
    date_iso: str
    persons: int = 1
    old_status: str = ""
    new_status: str
    remarks: str = ""
    edited_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
