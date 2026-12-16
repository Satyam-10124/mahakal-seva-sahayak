"""Phase 2 CLI Text-Mode Call Simulator for Mahakal Seva Sahayak.

Run interactive mode:
    python tests/simulate_call.py --phone 9826012345

Run automated 2-minute live demo script (Section 11):
    python tests/simulate_call.py --demo-script
"""
from __future__ import annotations

import argparse
import asyncio

from agent.bot import TextConversationAgent
from core.queue_db import get_queue_db
from sheets.catalog import get_catalog_service

DEMO_TURNS = [
    "भस्म आरती का समय और क्या पहन के आना है?",
    "श्रृंगार बुक करना है कल के लिए 2 व्यक्ति",
    "राहुल शर्मा",
    "हाँ यही नंबर है",
    "इंदौर",
    "हाँ सही है जी",
    "धन्यवाद",
]


async def run_simulator(phone: str, demo_script: bool, offline: bool, use_http: bool) -> None:
    await get_queue_db().init()
    await get_catalog_service().refresh()

    agent = TextConversationAgent(
        caller_phone=phone,
        use_http_tools=use_http,
        force_offline_brain=offline,
    )
    greeting = await agent.start()
    print(f"\n[CALL {agent.call_id}] Started")
    print(f"सेवा सहायक: {greeting}\n")

    if demo_script:
        for turn in DEMO_TURNS:
            print(f"भक्त: {turn}")
            ans = await agent.reply(turn)
            print(f"सेवा सहायक: {ans}\n")
            if agent.ended:
                break
    else:
        print("(Type in Hindi/Hinglish/English. Type 'exit' to hang up.)\n")
        while not agent.ended:
            try:
                user_msg = input("भक्त: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if user_msg.lower() in ("exit", "quit"):
                break
            ans = await agent.reply(user_msg)
            print(f"सेवा सहायक: {ans}\n")

    summary = await agent.finish()
    print(
        f"[CALL ENDED] id={summary['call_id']} | cost=₹{summary['estimated_cost_inr']} "
        f"| first_latency={agent.first_latency_ms}ms | synced_sheets={summary['synced_to_sheets']}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Mahakal Seva Sahayak CLI Call Simulator")
    parser.add_argument("--phone", default="9826012345", help="Simulated caller phone")
    parser.add_argument("--demo-script", action="store_true", help="Run scripted demo conversation")
    parser.add_argument("--offline", action="store_true", help="Force deterministic offline mode")
    parser.add_argument("--http", action="store_true", help="Call running FastAPI /tools endpoints")
    args = parser.parse_args()

    asyncio.run(run_simulator(args.phone, args.demo_script, args.offline, args.http))
