from __future__ import annotations

import time
from typing import Optional

from core.config import get_settings
from core.logging import setup_logging
from core.models import GeneralInfoItem, SevaCatalogItem
from core.queue_db import get_queue_db
from sheets.client import TAB_CATALOG, TAB_GENERAL_INFO, SheetsUnavailableError, get_sheets_client

logger = setup_logging("sheets.catalog")

# Default Ujjain Mahakal office seed catalog (staff own & edit this in Google Sheets)
DEFAULT_SEVA_CATALOG: list[SevaCatalogItem] = [
    SevaCatalogItem(
        seva_id="BHASM",
        seva_name="भस्म आरती",
        timing="सुबह 4:00 बजे (प्रवेश रात्रि 1:30–2:30 बजे)",
        duration="2 घंटे",
        dakshina="मंदिर नियमानुसार (टीम पुष्टि के समय जानकारी देगी)",
        daily_limit=100,
        advance_days=30,
        documents="मूल आधार कार्ड अनिवार्य",
        dress_code="पुरुष: धोती-सोला; महिला: साड़ी अनिवार्य",
        rules="नंदी हॉल/गर्भगृह प्रवेश मंदिर प्रशासन के नियमानुसार होता है। समय से 2 घंटे पूर्व पहुँचना आवश्यक है।",
        active=True,
    ),
    SevaCatalogItem(
        seva_id="SHRINGAR",
        seva_name="श्रृंगार आरती / विशेष श्रृंगार",
        timing="प्रातः 7:30 बजे एवं संध्या 6:30 बजे",
        duration="45 मिनट",
        dakshina="टीम द्वारा पुष्टि के समय बताई जाएगी",
        daily_limit=40,
        advance_days=30,
        documents="आधार कार्ड",
        dress_code="साधारण पारंपरिक भारतीय वस्त्र",
        rules="श्रृंगार सामग्री एवं संकल्प विवरण 1 दिन पूर्व टीम को कन्फर्म करना आवश्यक है।",
        active=True,
    ),
    SevaCatalogItem(
        seva_id="SANDHYA",
        seva_name="संध्या आरती",
        timing="शाम 7:00 बजे",
        duration="45 मिनट",
        dakshina="मंदिर नियमानुसार",
        daily_limit=60,
        advance_days=15,
        documents="आधार कार्ड",
        dress_code="पारंपरिक वस्त्र",
        rules="आरती से 45 मिनट पूर्व प्रवेश द्वार पर पहुँचना आवश्यक है।",
        active=True,
    ),
    SevaCatalogItem(
        seva_id="SHAYAN",
        seva_name="शयन आरती",
        timing="रात्रि 10:30 बजे",
        duration="30 मिनट",
        dakshina="मंदिर नियमानुसार",
        daily_limit=60,
        advance_days=15,
        documents="आधार कार्ड",
        dress_code="पारंपरिक वस्त्र",
        rules="रात्रि 10:00 बजे तक परिसर में उपस्थित रहना आवश्यक है।",
        active=True,
    ),
    SevaCatalogItem(
        seva_id="DARSHAN",
        seva_name="शीघ्र दर्शन सहायता",
        timing="सुबह 6:00 बजे से रात्रि 10:00 बजे तक",
        duration="45–60 मिनट",
        dakshina="मंदिर शुल्क अनुसार",
        daily_limit=150,
        advance_days=15,
        documents="आधार कार्ड",
        dress_code="शालीन पारंपरिक वस्त्र",
        rules="पर्व एवं सोमवार को भीड़ के अनुसार समय में परिवर्तन संभव है।",
        active=True,
    ),
    SevaCatalogItem(
        seva_id="ABHISHEK",
        seva_name="रुद्राभिषेक पूजा",
        timing="सुबह 7:00 बजे से दोपहर 12:00 बजे तक",
        duration="1.5 घंटे",
        dakshina="पूजा प्रकार के अनुसार (टीम द्वारा जानकारी दी जाएगी)",
        daily_limit=30,
        advance_days=30,
        documents="आधार कार्ड",
        dress_code="पुरुष: धोती-कुर्ता; महिला: साड़ी/सलवार सूट",
        rules="पूजा में यजमान का नाम व गोत्र पहले नोट कराया जाता है। सामग्री की व्यवस्था कार्यालय द्वारा हो जाती है।",
        active=True,
    ),
    SevaCatalogItem(
        seva_id="PUJA",
        seva_name="विशेष पूजा / कालसर्प एवं महामृत्युंजय जप",
        timing="सुबह 8:00 बजे से शाम 5:00 बजे तक",
        duration="2–3 घंटे",
        dakshina="पंडित जी के कार्यालय द्वारा पुष्टि के समय बताई जाएगी",
        daily_limit=20,
        advance_days=45,
        documents="आधार कार्ड",
        dress_code="पारंपरिक वस्त्र",
        rules="संकल्प एवं मुहूर्त हेतु पंडित जी की टीम कॉल करके विस्तृत मार्गदर्शन देगी।",
        active=True,
    ),
]

DEFAULT_GENERAL_INFO: list[GeneralInfoItem] = [
    GeneralInfoItem(
        topic="स्थान (Location)",
        details="श्री महाकालेश्वर मंदिर क्षेत्र, जयसिंहपुरा, उज्जैन (मध्य प्रदेश)। उज्जैन रेलवे स्टेशन से लगभग 2 किमी दूरी पर।",
    ),
    GeneralInfoItem(
        topic="पार्किंग (Parking)",
        details="महाकाल लोक (हरसिद्धि / त्रिवेणी संग्रहालय) पार्किंग एवं कर्कराज पार्किंग उपलब्ध है। वहाँ से ई-रिक्शा सुविधा मिलती है।",
    ),
    GeneralInfoItem(
        topic="प्रसाद (Prasad)",
        details="लड्डू प्रसाद मंदिर परिसर के आधिकारिक काउंटर से प्राप्त किया जा सकता है।",
    ),
    GeneralInfoItem(
        topic="मोबाइल व लॉकर",
        details="मंदिर के मुख्य गर्भगृह एवं आरती क्षेत्र में मोबाइल ले जाना प्रतिबंधित है। प्रवेश द्वार के पास निःशुल्क लॉकर उपलब्ध हैं।",
    ),
    GeneralInfoItem(
        topic="कार्यालय संपर्क समय",
        details="पंडित जी के सेवा कार्यालय की टीम सुबह 7:00 बजे से रात्रि 9:00 बजे तक WhatsApp एवं कॉल पर पुष्टि करती है।",
    ),
]

SEVA_ALIASES: dict[str, str] = {
    "bhasm": "BHASM",
    "bhasma": "BHASM",
    "bhasm aarti": "BHASM",
    "bhasma aarti": "BHASM",
    "भस्म": "BHASM",
    "भस्म आरती": "BHASM",
    "shringar": "SHRINGAR",
    "shringaar": "SHRINGAR",
    "श्रृंगार": "SHRINGAR",
    "श्रृंगार आरती": "SHRINGAR",
    "sandhya": "SANDHYA",
    "sandhya aarti": "SANDHYA",
    "संध्या": "SANDHYA",
    "संध्या आरती": "SANDHYA",
    "shayan": "SHAYAN",
    "shayan aarti": "SHAYAN",
    "शयन": "SHAYAN",
    "शयन आरती": "SHAYAN",
    "darshan": "DARSHAN",
    "shighra darshan": "DARSHAN",
    "दर्शन": "DARSHAN",
    "शीघ्र दर्शन": "DARSHAN",
    "abhishek": "ABHISHEK",
    "rudrabhishek": "ABHISHEK",
    "अभिषेक": "ABHISHEK",
    "रुद्राभिषेक": "ABHISHEK",
    "puja": "PUJA",
    "pooja": "PUJA",
    "kaalsarp": "PUJA",
    "kaal sarp": "PUJA",
    "mahamrityunjaya": "PUJA",
    "पूजा": "PUJA",
    "विशेष पूजा": "PUJA",
}


class CatalogService:
    """In-memory + SQLite cached Seva Catalog & General Info backed by Google Sheets."""

    def __init__(self) -> None:
        self._items: list[SevaCatalogItem] = []
        self._general_info: list[GeneralInfoItem] = []
        self._last_refreshed: float = 0.0

    def invalidate_cache(self) -> None:
        self._last_refreshed = 0.0

    def _parse_catalog_rows(self, rows: list[list[str]]) -> list[SevaCatalogItem]:
        items: list[SevaCatalogItem] = []
        for row in rows[1:]:  # Skip header row 1
            if not row or not row[0].strip():
                continue
            padded = row + [""] * max(0, 11 - len(row))
            try:
                daily_limit = int(padded[5].strip()) if padded[5].strip().isdigit() else 50
            except ValueError:
                daily_limit = 50
            try:
                advance_days = int(padded[6].strip()) if padded[6].strip().isdigit() else 30
            except ValueError:
                advance_days = 30
            active_str = padded[10].strip().upper()
            active = active_str in ("Y", "YES", "TRUE", "1", "हाँ", "")
            items.append(
                SevaCatalogItem(
                    seva_id=padded[0].strip().upper(),
                    seva_name=padded[1].strip(),
                    timing=padded[2].strip(),
                    duration=padded[3].strip(),
                    dakshina=padded[4].strip() or "—",
                    daily_limit=daily_limit,
                    advance_days=advance_days,
                    documents=padded[7].strip(),
                    dress_code=padded[8].strip(),
                    rules=padded[9].strip(),
                    active=active,
                )
            )
        return items

    def _parse_general_rows(self, rows: list[list[str]]) -> list[GeneralInfoItem]:
        items: list[GeneralInfoItem] = []
        for row in rows[1:]:
            if len(row) >= 2 and row[0].strip():
                items.append(GeneralInfoItem(topic=row[0].strip(), details=row[1].strip()))
        return items

    async def refresh(self, force: bool = False) -> list[SevaCatalogItem]:
        ttl = get_settings().catalog_cache_ttl_sec
        now = time.monotonic()
        if not force and self._items and (now - self._last_refreshed) < ttl:
            return self._items

        sheets = get_sheets_client()
        db = get_queue_db()

        if sheets.is_configured():
            try:
                cat_rows = await sheets.read_all_rows(TAB_CATALOG)
                parsed = self._parse_catalog_rows(cat_rows)
                if parsed:
                    self._items = parsed
                    await db.save_catalog([it.model_dump() for it in parsed])
                try:
                    gen_rows = await sheets.read_all_rows(TAB_GENERAL_INFO)
                    gen_parsed = self._parse_general_rows(gen_rows)
                    if gen_parsed:
                        self._general_info = gen_parsed
                        await db.save_general_info([g.model_dump() for g in gen_parsed])
                except SheetsUnavailableError:
                    pass
                self._last_refreshed = now
                logger.info("Catalog refreshed from Google Sheets (%d sevas)", len(self._items))
                return self._items
            except SheetsUnavailableError as exc:
                logger.warning("Sheets unavailable for catalog refresh; using cache/seed: %s", exc)

        # Fallback 1: SQLite cache
        cached = await db.load_catalog()
        if cached:
            self._items = [SevaCatalogItem(**c) for c in cached]
            cached_gen = await db.load_general_info()
            self._general_info = (
                [GeneralInfoItem(**g) for g in cached_gen] if cached_gen else list(DEFAULT_GENERAL_INFO)
            )
            self._last_refreshed = now
            return self._items

        # Fallback 2: Default seed catalog (persisted into SQLite cache)
        self._items = list(DEFAULT_SEVA_CATALOG)
        self._general_info = list(DEFAULT_GENERAL_INFO)
        await db.save_catalog([it.model_dump() for it in self._items])
        await db.save_general_info([g.model_dump() for g in self._general_info])
        self._last_refreshed = now
        return self._items

    async def get_all_sevas(self) -> list[SevaCatalogItem]:
        return await self.refresh()

    async def get_general_info(self) -> list[GeneralInfoItem]:
        await self.refresh()
        return self._general_info

    async def find_seva(self, seva_query: str) -> Optional[SevaCatalogItem]:
        items = await self.refresh()
        if not seva_query:
            return None
        q = seva_query.strip().lower()

        # 1. Direct seva_id match
        for it in items:
            if it.seva_id.lower() == q:
                return it

        # 2. Alias map match
        if q in SEVA_ALIASES:
            target_id = SEVA_ALIASES[q]
            for it in items:
                if it.seva_id == target_id:
                    return it

        # 3. Substring match on seva_name or aliases
        for alias, target_id in SEVA_ALIASES.items():
            if alias in q:
                for it in items:
                    if it.seva_id == target_id:
                        return it

        for it in items:
            if q in it.seva_name.lower() or it.seva_name.lower() in q:
                return it

        return None

    async def format_for_prompt(self) -> tuple[str, str]:
        """Render authoritative catalog and general info blocks for LLM system prompt injection."""
        items = await self.refresh()
        gen = await self.get_general_info()

        seva_lines: list[str] = []
        for it in items:
            status = "सक्रिय (उपलब्ध)" if it.active else "अस्थायी रूप से बंद"
            seva_lines.append(
                f"- [{it.seva_id}] {it.seva_name} ({status}) | समय: {it.timing} | अवधि: {it.duration} | "
                f"दक्षिणा/शुल्क: {it.dakshina} | प्रति दिन सीमा: {it.daily_limit} | "
                f"अग्रिम बुकिंग: {it.advance_days} दिन | दस्तावेज़: {it.documents} | "
                f"ड्रेस कोड: {it.dress_code} | नियम: {it.rules}"
            )

        gen_lines = [f"- {g.topic}: {g.details}" for g in gen]
        return "\n".join(seva_lines), "\n".join(gen_lines)


_catalog_service: Optional[CatalogService] = None


def get_catalog_service() -> CatalogService:
    global _catalog_service
    if _catalog_service is None:
        _catalog_service = CatalogService()
    return _catalog_service
