"""Reset demo rows in SQLite and Google Sheets (requires DEMO=1)."""
from __future__ import annotations

import asyncio
import sys

from core.config import get_settings
from core.queue_db import get_queue_db
from sheets.client import TAB_CALL_LOGS, TAB_CALLBACKS, TAB_REQUESTS, get_sheets_client


async def main() -> None:
    if not get_settings().is_demo:
        print("ERROR: DEMO=1 is required to run demo_reset.py", file=sys.stderr)
        sys.exit(1)

    await get_queue_db().clear_demo_data()
    print("Cleared local SQLite demo tables.")

    sheets = get_sheets_client()
    if sheets.is_configured():
        for tab in (TAB_REQUESTS, TAB_CALLBACKS, TAB_CALL_LOGS):
            await sheets.clear_data_rows(tab)
        print("Cleared Google Sheets demo rows (सभी अनुरोध, कॉलबैक, कॉल लॉग).")
    else:
        print("Google Sheets unconfigured — skipped remote clear.")


if __name__ == "__main__":
    asyncio.run(main())
