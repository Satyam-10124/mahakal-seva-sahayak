from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Optional

import aiosqlite

from core.config import get_settings
from core.logging import setup_logging

logger = setup_logging("core.queue_db")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS write_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    op_type TEXT NOT NULL,           -- 'append_request' | 'append_callback' | 'append_call_log' | 'notify'
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',  -- 'pending' | 'synced' | 'failed'
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS catalog_cache (
    seva_id TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS general_info_cache (
    topic TEXT PRIMARY KEY,
    details TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS requests_mirror (
    request_id TEXT PRIMARY KEY,
    phone TEXT NOT NULL,
    seva_id TEXT NOT NULL,
    seva_name TEXT NOT NULL,
    date_iso TEXT NOT NULL,
    persons INTEGER NOT NULL,
    status TEXT NOT NULL,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS callbacks_mirror (
    callback_id TEXT PRIMARY KEY,
    phone TEXT NOT NULL,
    status TEXT NOT NULL,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calls_mirror (
    call_id TEXT PRIMARY KEY,
    phone TEXT NOT NULL,
    topic TEXT NOT NULL,
    duration_sec INTEGER NOT NULL,
    estimated_cost_inr REAL NOT NULL,
    latency_ms REAL,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_requests_seva_date ON requests_mirror(seva_id, date_iso, status);
CREATE INDEX IF NOT EXISTS idx_requests_phone ON requests_mirror(phone);
CREATE INDEX IF NOT EXISTS idx_queue_status ON write_queue(status);
"""


class QueueDB:
    """Async SQLite write-ahead queue + local cache/mirror for graceful offline degradation."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or get_settings().sqlite_path
        self._initialized = False

    async def init(self) -> None:
        if self._initialized:
            return
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as db:
            await db.executescript(SCHEMA_SQL)
            await db.commit()
        self._initialized = True

    async def enqueue(self, op_type: str, payload: dict[str, Any]) -> int:
        await self.init()
        now = datetime.utcnow().isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "INSERT INTO write_queue (op_type, payload_json, status, attempts, created_at, updated_at) "
                "VALUES (?, ?, 'pending', 0, ?, ?)",
                (op_type, json.dumps(payload, ensure_ascii=False), now, now),
            )
            await db.commit()
            return int(cur.lastrowid or 0)

    async def get_pending_queue(self, limit: int = 50) -> list[dict[str, Any]]:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM write_queue WHERE status = 'pending' ORDER BY id ASC LIMIT ?",
                (limit,),
            )
            rows = await cur.fetchall()
            return [
                {
                    "id": r["id"],
                    "op_type": r["op_type"],
                    "payload": json.loads(r["payload_json"]),
                    "attempts": r["attempts"],
                }
                for r in rows
            ]

    async def mark_queue_synced(self, row_id: int) -> None:
        await self.init()
        now = datetime.utcnow().isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE write_queue SET status = 'synced', updated_at = ? WHERE id = ?",
                (now, row_id),
            )
            await db.commit()

    async def mark_queue_retry(self, row_id: int, error: str, max_attempts: int = 20) -> None:
        await self.init()
        now = datetime.utcnow().isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("SELECT attempts FROM write_queue WHERE id = ?", (row_id,))
            row = await cur.fetchone()
            attempts = (row[0] if row else 0) + 1
            new_status = "failed" if attempts >= max_attempts else "pending"
            await db.execute(
                "UPDATE write_queue SET attempts = ?, status = ?, last_error = ?, updated_at = ? WHERE id = ?",
                (attempts, new_status, error[:300], now, row_id),
            )
            await db.commit()

    async def pending_queue_count(self) -> int:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("SELECT COUNT(*) FROM write_queue WHERE status = 'pending'")
            row = await cur.fetchone()
            return int(row[0] if row else 0)

    # --- Catalog & General Info Cache ---
    async def save_catalog(self, items: list[dict[str, Any]]) -> None:
        await self.init()
        now = datetime.utcnow().isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM catalog_cache")
            for it in items:
                await db.execute(
                    "INSERT OR REPLACE INTO catalog_cache (seva_id, data_json, updated_at) VALUES (?, ?, ?)",
                    (it["seva_id"], json.dumps(it, ensure_ascii=False), now),
                )
            await db.commit()

    async def load_catalog(self) -> list[dict[str, Any]]:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("SELECT data_json FROM catalog_cache ORDER BY seva_id ASC")
            rows = await cur.fetchall()
            return [json.loads(r[0]) for r in rows]

    async def save_general_info(self, items: list[dict[str, str]]) -> None:
        await self.init()
        now = datetime.utcnow().isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM general_info_cache")
            for it in items:
                await db.execute(
                    "INSERT OR REPLACE INTO general_info_cache (topic, details, updated_at) VALUES (?, ?, ?)",
                    (it["topic"], it["details"], now),
                )
            await db.commit()

    async def load_general_info(self) -> list[dict[str, str]]:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("SELECT topic, details FROM general_info_cache")
            rows = await cur.fetchall()
            return [{"topic": r[0], "details": r[1]} for r in rows]

    # --- Local Mirrors ---
    async def save_request_mirror(self, rec: dict[str, Any]) -> None:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT OR REPLACE INTO requests_mirror "
                "(request_id, phone, seva_id, seva_name, date_iso, persons, status, data_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rec["request_id"],
                    rec["phone"],
                    rec["seva_id"],
                    rec["seva_name"],
                    rec["date_iso"],
                    int(rec["persons"]),
                    rec["status"],
                    json.dumps(rec, ensure_ascii=False),
                    rec["created_at"],
                ),
            )
            await db.commit()

    async def update_request_status_mirror(self, request_id: str, new_status: str) -> None:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "SELECT data_json FROM requests_mirror WHERE request_id = ?", (request_id,)
            )
            row = await cur.fetchone()
            if row:
                data = json.loads(row[0])
                data["status"] = new_status
                await db.execute(
                    "UPDATE requests_mirror SET status = ?, data_json = ? WHERE request_id = ?",
                    (new_status, json.dumps(data, ensure_ascii=False), request_id),
                )
                await db.commit()

    async def count_booked_persons(self, seva_id: str, date_iso: str) -> int:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "SELECT COALESCE(SUM(persons), 0) FROM requests_mirror "
                "WHERE seva_id = ? AND date_iso = ? AND status IN ('लंबित', 'पक्का')",
                (seva_id, date_iso),
            )
            row = await cur.fetchone()
            return int(row[0] if row else 0)

    async def get_requests_by_phone(self, phone: str) -> list[dict[str, Any]]:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "SELECT data_json FROM requests_mirror WHERE phone = ? ORDER BY created_at DESC LIMIT 10",
                (phone,),
            )
            rows = await cur.fetchall()
            return [json.loads(r[0]) for r in rows]

    async def get_all_requests(self) -> list[dict[str, Any]]:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("SELECT data_json FROM requests_mirror ORDER BY created_at DESC")
            rows = await cur.fetchall()
            return [json.loads(r[0]) for r in rows]

    async def save_callback_mirror(self, rec: dict[str, Any]) -> None:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT OR REPLACE INTO callbacks_mirror (callback_id, phone, status, data_json, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    rec["callback_id"],
                    rec["phone"],
                    rec["status"],
                    json.dumps(rec, ensure_ascii=False),
                    rec["created_at"],
                ),
            )
            await db.commit()

    async def get_all_callbacks(self) -> list[dict[str, Any]]:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("SELECT data_json FROM callbacks_mirror ORDER BY created_at DESC")
            rows = await cur.fetchall()
            return [json.loads(r[0]) for r in rows]

    async def save_call_mirror(self, rec: dict[str, Any], latency_ms: Optional[float] = None) -> None:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT OR REPLACE INTO calls_mirror "
                "(call_id, phone, topic, duration_sec, estimated_cost_inr, latency_ms, data_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rec["call_id"],
                    rec["phone"],
                    rec["topic"],
                    int(rec["duration_sec"]),
                    float(rec["estimated_cost_inr"]),
                    latency_ms,
                    json.dumps(rec, ensure_ascii=False),
                    rec["started_at"],
                ),
            )
            await db.commit()

    async def get_all_calls(self) -> list[dict[str, Any]]:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("SELECT data_json, latency_ms FROM calls_mirror ORDER BY created_at DESC")
            rows = await cur.fetchall()
            out = []
            for r in rows:
                d = json.loads(r[0])
                d["latency_ms"] = r[1]
                out.append(d)
            return out

    async def clear_demo_data(self) -> None:
        await self.init()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM requests_mirror")
            await db.execute("DELETE FROM callbacks_mirror")
            await db.execute("DELETE FROM calls_mirror")
            await db.execute("DELETE FROM write_queue")
            await db.commit()


_default_db: Optional[QueueDB] = None


def get_queue_db() -> QueueDB:
    global _default_db
    if _default_db is None:
        _default_db = QueueDB()
    return _default_db
