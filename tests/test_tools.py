from __future__ import annotations

import hashlib
import hmac
import json
import statistics
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from agent.bot import TextConversationAgent
from api.main import app
from api.routes.tools import execute_tool
from core.config import get_settings
from core.cost import calculate_call_cost
from core.dates_hi import today_ist
from core.logging import mask_phones_in_text
from core.phone import format_phone_digit_by_digit, normalize_indian_phone
from core.queue_db import get_queue_db
from scheduler.jobs import build_daily_summary_text
from sheets.catalog import DEFAULT_SEVA_CATALOG, get_catalog_service
from sheets.client import get_sheets_client


@pytest.fixture(autouse=True)
async def reset_demo_state():
    db = get_queue_db()
    await db.init()
    await db.clear_demo_data()
    await db.save_catalog([s.model_dump() for s in DEFAULT_SEVA_CATALOG])
    get_sheets_client().set_force_offline(True)  # Hermetic tests via SQLite mirror + queue
    get_catalog_service().invalidate_cache()
    await get_catalog_service().refresh(force=True)
    yield
    await db.clear_demo_data()


@pytest.mark.asyncio
async def test_1_info_matches_catalog_exact():
    res = await execute_tool("get_seva_info", {"seva_id": "भस्म आरती"})
    assert res["found"] is True
    assert res["seva"]["seva_id"] == "BHASM"
    assert "4:00" in res["seva"]["timing"]
    assert "धोती" in res["seva"]["dress_code"]


@pytest.mark.asyncio
async def test_2_booking_parson_3_persons_and_status_pending():
    expected_iso = (today_ist() + timedelta(days=2)).isoformat()
    res = await execute_tool(
        "create_request",
        {
            "seva_id": "BHASM",
            "date": "परसों",
            "persons": 3,
            "name": "राजेश शर्मा",
            "phone": "9826012345",
            "city": "इंदौर",
            "notes": "गोत्र भारद्वाज",
            "call_id": "TEST-CALL-001",
        },
    )
    assert res["ok"] is True
    assert res["date_iso"] == expected_iso
    assert res["persons"] == 3
    assert res["status"] == "लंबित"  # NEVER confirmed by AI
    assert res["phone_readback"] == "9 8 2 6 0 1 2 3 4 5"

    # Verify persisted in mirror + queued for Sheets sync
    reqs = await get_queue_db().get_requests_by_phone("919826012345")
    assert len(reqs) == 1
    assert reqs[0]["date_iso"] == expected_iso


@pytest.mark.asyncio
async def test_3_readback_digit_by_digit_and_correction_mid_flow():
    agent = TextConversationAgent(caller_phone="9826099887", force_offline_brain=True)
    greeting = await agent.start()
    assert "जय श्री महाकाल" in greeting

    r1 = await agent.reply("भस्म आरती बुक करनी है परसों के लिए 3 व्यक्ति")
    assert "नाम" in r1
    r2 = await agent.reply("अमित वर्मा")
    assert "नौ-आठ-दो" in r2  # Grouped spoken Hindi digits
    r3 = await agent.reply("हाँ यही नंबर है")
    assert "शहर" in r3
    r4 = await agent.reply("भोपाल")
    # Human conversational read-back with grouped phone digits and "सही है जी?"
    assert "नौ-आठ-दो" in r4
    assert "सही है जी?" in r4

    # Mid-flow correction: change 3 -> 4 persons
    r5 = await agent.reply("नहीं जी 4 व्यक्ति कर दीजिए")
    assert "4" in r5
    assert "सही है जी?" in r5

    r6 = await agent.reply("हाँ सही है")
    assert "लिख लिया" in r6
    assert "पक्का हो गया" not in r6
    assert "REQ-" not in r6  # Banned technical IDs never spoken aloud

    reqs = await get_queue_db().get_requests_by_phone("919826099887")
    assert len(reqs) == 1
    assert reqs[0]["persons"] == 4


@pytest.mark.asyncio
async def test_4_date_beyond_advance_window_rejected():
    far_date = (today_ist() + timedelta(days=45)).isoformat()
    avail = await execute_tool(
        "check_availability", {"seva_id": "BHASM", "date": far_date, "persons": 2}
    )
    assert avail["available"] is False
    assert "30 दिन" in avail["reason"]


@pytest.mark.asyncio
async def test_5_unknown_question_creates_callback():
    agent = TextConversationAgent(caller_phone="9826055443", force_offline_brain=True)
    await agent.start()
    reply = await agent.reply("क्या मंदिर के पास कोई विशेष हेलीकॉप्टर सुविधा उपलब्ध है?")
    assert "कॉलबैक" in reply or "टीम" in reply

    cbs = await get_queue_db().get_all_callbacks()
    assert len(cbs) == 1
    assert cbs[0]["status"] == "लंबित"


def test_6_apps_script_status_webhook_hmac_verified():
    settings = get_settings()
    client = TestClient(app)

    payload = {
        "request_id": "REQ-1217-ABCD",
        "name": "सुरेश गुप्ता",
        "phone": "919826012345",
        "seva_name": "भस्म आरती",
        "date_iso": today_ist().isoformat(),
        "persons": 2,
        "old_status": "लंबित",
        "new_status": "पक्का",
        "remarks": "रात्रि 2 बजे पहुँचें",
    }
    raw = json.dumps(payload).encode("utf-8")

    # Reject bad signature
    bad = client.post("/notify/status", content=raw, headers={"X-Signature": "sha256=bad"})
    assert bad.status_code == 401

    # Accept valid HMAC-SHA256
    sig = hmac.new(settings.apps_script_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    good = client.post(
        "/notify/status",
        content=raw,
        headers={"X-Signature": f"sha256={sig}", "Content-Type": "application/json"},
    )
    assert good.status_code == 200
    body = good.json()
    assert body["ok"] is True
    assert body["new_status"] == "पक्का"
    assert body["notification"]["ok"] is True


@pytest.mark.asyncio
async def test_7_and_8_catalog_cache_and_offline_queue():
    # Sheets forced offline -> request must queue in SQLite AND still succeed
    res = await execute_tool(
        "create_request",
        {
            "seva_id": "SHRINGAR",
            "date": "कल",
            "persons": 2,
            "name": "नेहा जोशी",
            "phone": "9826077788",
            "city": "उज्जैन",
        },
    )
    assert res["ok"] is True
    assert res["synced_to_sheets"] is False
    assert await get_queue_db().pending_queue_count() >= 1

    # Catalog update reflected immediately after cache refresh
    db = get_queue_db()
    items = await db.load_catalog()
    for it in items:
        if it["seva_id"] == "BHASM":
            it["timing"] = "सुबह 4:15 बजे (अद्यतन)"
    await db.save_catalog(items)
    get_catalog_service().invalidate_cache()
    info = await execute_tool("get_seva_info", {"seva_id": "BHASM"})
    assert "4:15" in info["seva"]["timing"]


@pytest.mark.asyncio
async def test_9_daily_summary_matches_seeded_data():
    await execute_tool(
        "create_request",
        {
            "seva_id": "SHRINGAR",
            "date": "आज",
            "persons": 2,
            "name": "पवन तिवारी",
            "phone": "9826011122",
            "city": "उज्जैन",
        },
    )
    await execute_tool(
        "create_callback",
        {
            "phone": "9826011122",
            "name": "पवन तिवारी",
            "question_summary": "पंडित जी से विशेष मुहूर्त",
            "reason": "पंडित जी से बात",
        },
    )
    summary = await build_daily_summary_text(today_ist())
    assert "श्रृंगार" in summary
    assert "लंबित कॉलबैक: 1" in summary


@pytest.mark.asyncio
async def test_10_cost_logging_privacy_and_10_call_latency():
    # Cost rate check <= ₹3/min
    cost = calculate_call_cost(120.0)
    assert cost.rate_per_min_inr <= 3.0
    assert cost.total_inr == round(2.0 * cost.rate_per_min_inr, 2)

    # Privacy check: phone numbers masked in logs
    masked = mask_phones_in_text("Caller +91 9826012345 booked")
    assert "9826012345" not in masked
    assert "2345" in masked
    assert normalize_indian_phone("98260-12345") == "919826012345"
    assert format_phone_digit_by_digit("9826012345") == "9 8 2 6 0 1 2 3 4 5"

    # Run 10 full simulated calls and assert p50 latency < 800ms (P0 human-like target)
    latencies: list[float] = []
    for i in range(10):
        agent = TextConversationAgent(caller_phone=f"98260000{i:02d}", force_offline_brain=True)
        await agent.start()
        t0 = time.monotonic()
        ans = await agent.reply("भस्म आरती का समय और ड्रेस कोड क्या है?")
        latencies.append((time.monotonic() - t0) * 1000)
        assert "सुबह चार बजे" in ans  # Normalized spoken Hindi time before TTS
        await agent.reply("धन्यवाद")
        end_res = await agent.finish()
        assert end_res["ok"] is True

    assert statistics.median(latencies) < 800.0
