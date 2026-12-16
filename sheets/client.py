from __future__ import annotations

import asyncio
import os
from typing import Any, Optional

import gspread
from google.oauth2.service_account import Credentials

from core.config import get_settings
from core.logging import setup_logging

logger = setup_logging("sheets.client")

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Tab names (exact Hindi specification)
TAB_CATALOG = "सेवा सूची"
TAB_GENERAL_INFO = "सामान्य जानकारी"
TAB_REQUESTS = "सभी अनुरोध"
TAB_TODAY = "आज की सूची"
TAB_TOMORROW = "कल की सूची"
TAB_CALLBACKS = "कॉलबैक"
TAB_CALL_LOGS = "कॉल लॉग"
TAB_DASHBOARD = "डैशबोर्ड"


class SheetsUnavailableError(RuntimeError):
    """Raised when Google Sheets is unconfigured, offline, or rate-limited."""


class SheetsClient:
    """Async-safe wrapper around gspread using asyncio.to_thread."""

    def __init__(self) -> None:
        self._gc: Optional[gspread.Client] = None
        self._spreadsheet: Optional[gspread.Spreadsheet] = None
        self._force_offline: bool = False

    def set_force_offline(self, offline: bool) -> None:
        """Used in tests to simulate Google Sheets outage and verify SQLite queue fallback."""
        self._force_offline = offline

    def is_configured(self) -> bool:
        if self._force_offline:
            return False
        settings = get_settings()
        return bool(settings.sheet_id and os.path.exists(settings.google_creds_json))

    def _connect_sync(self) -> gspread.Spreadsheet:
        if self._force_offline:
            raise SheetsUnavailableError("Sheets forced offline (test mode)")
        settings = get_settings()
        if not settings.sheet_id:
            raise SheetsUnavailableError("SHEET_ID not configured")
        if not os.path.exists(settings.google_creds_json):
            raise SheetsUnavailableError(
                f"Google service account JSON not found at {settings.google_creds_json}"
            )
        if self._spreadsheet is None:
            creds = Credentials.from_service_account_file(
                settings.google_creds_json, scopes=SCOPES
            )
            self._gc = gspread.authorize(creds)
            self._spreadsheet = self._gc.open_by_key(settings.sheet_id)
        return self._spreadsheet

    async def get_spreadsheet(self) -> gspread.Spreadsheet:
        try:
            return await asyncio.to_thread(self._connect_sync)
        except SheetsUnavailableError:
            raise
        except Exception as exc:
            self._spreadsheet = None
            raise SheetsUnavailableError(f"Google Sheets connection error: {exc}") from exc

    async def read_all_rows(self, tab_name: str) -> list[list[str]]:
        def _read() -> list[list[str]]:
            ss = self._connect_sync()
            ws = ss.worksheet(tab_name)
            return ws.get_all_values()

        try:
            return await asyncio.to_thread(_read)
        except SheetsUnavailableError:
            raise
        except Exception as exc:
            self._spreadsheet = None
            raise SheetsUnavailableError(f"Failed reading '{tab_name}': {exc}") from exc

    async def append_row(self, tab_name: str, row: list[Any]) -> None:
        def _append() -> None:
            ss = self._connect_sync()
            ws = ss.worksheet(tab_name)
            ws.append_row(row, value_input_option="USER_ENTERED")

        try:
            await asyncio.to_thread(_append)
        except SheetsUnavailableError:
            raise
        except Exception as exc:
            self._spreadsheet = None
            raise SheetsUnavailableError(f"Failed appending to '{tab_name}': {exc}") from exc

    async def clear_data_rows(self, tab_name: str) -> None:
        """Delete all rows below header row 1 (used for demo reset)."""
        def _clear() -> None:
            ss = self._connect_sync()
            ws = ss.worksheet(tab_name)
            row_count = len(ws.get_all_values())
            if row_count > 1:
                ws.batch_clear([f"A2:Z{row_count}"])

        try:
            await asyncio.to_thread(_clear)
        except SheetsUnavailableError:
            raise
        except Exception as exc:
            raise SheetsUnavailableError(f"Failed clearing '{tab_name}': {exc}") from exc


_client: Optional[SheetsClient] = None


def get_sheets_client() -> SheetsClient:
    global _client
    if _client is None:
        _client = SheetsClient()
    return _client
