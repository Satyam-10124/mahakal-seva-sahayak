from __future__ import annotations

import asyncio
import uuid
from datetime import date, timedelta
from typing import Optional

from core.dates_hi import compute_urgency_hi, format_date_hi, now_ist, parse_hindi_date, today_ist
from core.logging import setup_logging
from core.models import AvailabilityResult, SevaRequestCreate, SevaRequestRecord
from core.phone import classify_local_or_outstation, is_valid_indian_phone, normalize_indian_phone
from core.queue_db import get_queue_db
from sheets.catalog import get_catalog_service
from sheets.client import TAB_REQUESTS, SheetsUnavailableError, get_sheets_client

logger = setup_logging("sheets.requests")


class RequestService:
    """Handles availability checks, non-blocking async request creation, status lookup & Sheets sync."""

    async def _count_booked_on_date(self, seva_id: str, seva_name: str, date_iso: str) -> int:
        # Fast <2ms local mirror read first so live calls NEVER stall on Sheets RTT
        db = get_queue_db()
        mirror_count = await db.count_booked_persons(seva_id, date_iso)

        sheets = get_sheets_client()
        if mirror_count == 0 and sheets.is_configured():
            try:
                rows = await sheets.read_all_rows(TAB_REQUESTS)
                total = 0
                for row in rows[1:]:
                    if len(row) < 13:
                        continue
                    row_seva = row[5].strip()
                    row_date = row[6].strip()
                    row_status = row[12].strip()
                    if (
                        row_date == date_iso
                        and row_status in ("लंबित", "पक्का")
                        and (row_seva == seva_name or row_seva.upper() == seva_id.upper())
                    ):
                        try:
                            total += int(row[7].strip())
                        except ValueError:
                            total += 1
                return total
            except SheetsUnavailableError as exc:
                logger.warning("Sheets unavailable during availability count; using SQLite mirror: %s", exc)

        return mirror_count

    async def is_repeat_bhakt(self, phone: str) -> bool:
        norm = normalize_indian_phone(phone)
        if not norm:
            return False
        db = get_queue_db()
        existing = await db.get_requests_by_phone(norm)
        if existing:
            return True

        sheets = get_sheets_client()
        if sheets.is_configured():
            try:
                rows = await sheets.read_all_rows(TAB_REQUESTS)
                for row in rows[1:]:
                    if len(row) >= 4 and normalize_indian_phone(row[3]) == norm:
                        return True
            except SheetsUnavailableError:
                pass
        return False

    async def check_availability(
        self, seva_query: str, raw_date: str, persons: int = 1, ref_date: Optional[date] = None
    ) -> AvailabilityResult:
        catalog = get_catalog_service()
        seva = await catalog.find_seva(seva_query)
        base = ref_date or today_ist()

        if not seva:
            return AvailabilityResult(
                available=False,
                seva_id=seva_query,
                date_iso="",
                remaining=0,
                reason="यह सेवा हमारी सूची में नहीं मिली। कृपया उपलब्ध सेवाओं में से चुनें।",
            )

        parsed_date = parse_hindi_date(raw_date, ref_date=base)
        if not parsed_date:
            return AvailabilityResult(
                available=False,
                seva_id=seva.seva_id,
                seva_name=seva.seva_name,
                date_iso="",
                remaining=0,
                daily_limit=seva.daily_limit,
                reason="तारीख समझ नहीं आई। कृपया तारीख दोबारा बताएँ (जैसे कल, परसों या 20 दिसंबर)।",
            )

        date_iso = parsed_date.isoformat()
        if not seva.active:
            return AvailabilityResult(
                available=False,
                seva_id=seva.seva_id,
                seva_name=seva.seva_name,
                date_iso=date_iso,
                remaining=0,
                daily_limit=seva.daily_limit,
                reason=f"{seva.seva_name} अभी अस्थायी रूप से बंद है।",
            )

        if parsed_date < base:
            return AvailabilityResult(
                available=False,
                seva_id=seva.seva_id,
                seva_name=seva.seva_name,
                date_iso=date_iso,
                remaining=0,
                daily_limit=seva.daily_limit,
                reason="बीती हुई तारीख के लिए अनुरोध नहीं लिखा जा सकता। कृपया आज या आने वाली तारीख चुनें।",
            )

        max_date = base + timedelta(days=seva.advance_days)
        if parsed_date > max_date:
            return AvailabilityResult(
                available=False,
                seva_id=seva.seva_id,
                seva_name=seva.seva_name,
                date_iso=date_iso,
                remaining=0,
                daily_limit=seva.daily_limit,
                reason=(
                    f"{seva.seva_name} के लिए अनुरोध केवल {seva.advance_days} दिन पहले तक "
                    f"({format_date_hi(max_date)} तक) ही लिखा जा सकता है। कृपया कोई नज़दीकी तारीख चुनें।"
                ),
            )

        booked = await self._count_booked_on_date(seva.seva_id, seva.seva_name, date_iso)
        remaining = max(0, seva.daily_limit - booked)

        if remaining < persons:
            return AvailabilityResult(
                available=False,
                seva_id=seva.seva_id,
                seva_name=seva.seva_name,
                date_iso=date_iso,
                remaining=remaining,
                daily_limit=seva.daily_limit,
                reason=(
                    f"{format_date_hi(parsed_date)} के लिए {seva.seva_name} में केवल {remaining} "
                    f"स्थान शेष हैं। कृपया कोई अन्य तारीख चुनें।"
                ),
            )

        return AvailabilityResult(
            available=True,
            seva_id=seva.seva_id,
            seva_name=seva.seva_name,
            date_iso=date_iso,
            remaining=remaining,
            daily_limit=seva.daily_limit,
            reason=f"{format_date_hi(parsed_date)} के लिए {seva.seva_name} उपलब्ध है ({remaining} स्थान शेष)।",
        )

    async def _background_sync_request(self, queue_id: int, record: SevaRequestRecord) -> None:
        sheets = get_sheets_client()
        db = get_queue_db()
        if not sheets.is_configured():
            return
        try:
            await sheets.append_row(TAB_REQUESTS, record.to_sheet_row())
            await db.mark_queue_synced(queue_id)
            logger.info("Background Sheets sync succeeded for %s", record.request_id)
        except SheetsUnavailableError as exc:
            await db.mark_queue_retry(queue_id, str(exc))
            logger.warning("Background Sheets sync deferred for %s: %s", record.request_id, exc)

    async def create_request(
        self, payload: SevaRequestCreate, non_blocking: bool = True
    ) -> tuple[SevaRequestRecord, bool]:
        """Create a seva request (status ALWAYS 'लंबित').

        P0 Latency Rule: writes to SQLite write-ahead queue (<2ms) and dispatches Sheets I/O
        asynchronously so live voice calls NEVER block on Google Sheets network latency.
        """
        phone_norm = normalize_indian_phone(payload.phone)
        if not is_valid_indian_phone(phone_norm):
            raise ValueError("कृपया दस अंकों का सही मोबाइल नंबर बताएँ जी।")

        avail = await self.check_availability(
            seva_query=payload.seva_id, raw_date=payload.date, persons=payload.persons
        )
        if not avail.available:
            raise ValueError(avail.reason)

        parsed_date = date.fromisoformat(avail.date_iso)
        repeat = await self.is_repeat_bhakt(phone_norm)
        now_dt = now_ist()
        request_id = f"REQ-{now_dt.strftime('%m%d')}-{uuid.uuid4().hex[:4].upper()}"

        record = SevaRequestRecord(
            request_id=request_id,
            created_at=now_dt.strftime("%Y-%m-%d %H:%M:%S"),
            name=payload.name.strip(),
            phone=phone_norm,
            city=payload.city.strip() or "उज्जैन",
            seva_id=avail.seva_id,
            seva_name=avail.seva_name,
            date_iso=avail.date_iso,
            persons=payload.persons,
            notes=payload.notes.strip(),
            urgency=compute_urgency_hi(parsed_date),
            local_or_outstation=classify_local_or_outstation(payload.city),
            repeat_bhakt=repeat,
            status="लंबित",
            remarks="",
            call_id=payload.call_id,
        )

        db = get_queue_db()
        await db.save_request_mirror(record.model_dump())
        queue_id = await db.enqueue("append_request", record.model_dump())

        sheets = get_sheets_client()
        synced = False
        if sheets.is_configured():
            if non_blocking:
                asyncio.create_task(self._background_sync_request(queue_id, record))
            else:
                try:
                    await sheets.append_row(TAB_REQUESTS, record.to_sheet_row())
                    await db.mark_queue_synced(queue_id)
                    synced = True
                except SheetsUnavailableError as exc:
                    await db.mark_queue_retry(queue_id, str(exc))

        logger.info(
            "Request %s recorded (%s, %s, %d persons, phone=%s, async_queued=%s)",
            record.request_id,
            record.seva_id,
            record.date_iso,
            record.persons,
            record.phone,
            not synced,
        )
        return record, synced

    async def get_request_status(self, phone: str) -> list[dict]:
        norm = normalize_indian_phone(phone)
        if not norm:
            return []

        sheets = get_sheets_client()
        if sheets.is_configured():
            try:
                rows = await sheets.read_all_rows(TAB_REQUESTS)
                matches: list[dict] = []
                for row in rows[1:]:
                    if len(row) >= 13 and normalize_indian_phone(row[3]) == norm:
                        matches.append(
                            {
                                "request_id": row[0],
                                "created_at": row[1],
                                "name": row[2],
                                "seva_name": row[5],
                                "date_iso": row[6],
                                "persons": int(row[7]) if row[7].isdigit() else 1,
                                "status": row[12],
                                "remarks": row[13] if len(row) > 13 else "",
                            }
                        )
                return list(reversed(matches[-5:]))
            except SheetsUnavailableError:
                pass

        db = get_queue_db()
        mirror_rows = await db.get_requests_by_phone(norm)
        return [
            {
                "request_id": r["request_id"],
                "created_at": r["created_at"],
                "name": r["name"],
                "seva_name": r["seva_name"],
                "date_iso": r["date_iso"],
                "persons": r["persons"],
                "status": r["status"],
                "remarks": r.get("remarks", ""),
            }
            for r in mirror_rows[:5]
        ]


_request_service: Optional[RequestService] = None


def get_request_service() -> RequestService:
    global _request_service
    if _request_service is None:
        _request_service = RequestService()
    return _request_service
