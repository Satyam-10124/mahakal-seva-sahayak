"""Seed or refresh the Seva Catalog & General Info into Google Sheets + SQLite cache."""
from __future__ import annotations

import asyncio

from sheets.catalog import get_catalog_service
from sheets.client import get_sheets_client
from sheets.setup_sheet import setup_spreadsheet


async def main() -> None:
    if get_sheets_client().is_configured():
        res = await setup_spreadsheet(seed_if_empty=True)
        print("Google Sheet initialized & seeded:", res)
    else:
        items = await get_catalog_service().refresh(force=True)
        print(f"Google Sheets not configured yet — seeded {len(items)} sevas into local SQLite cache.")


if __name__ == "__main__":
    asyncio.run(main())
