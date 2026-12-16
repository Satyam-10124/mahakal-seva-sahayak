"""Idempotent Google Sheets setup script for Mahakal Seva Sahayak.

Creates all 8 Hindi tabs with frozen bold headers (font 12), data-validation dropdowns,
conditional status colors, live TODAY() QUERY views, and a formula-only Dashboard.

Run:
    python -m sheets.setup_sheet
"""
from __future__ import annotations

import asyncio
from typing import Any

import gspread

from core.logging import setup_logging
from sheets.catalog import DEFAULT_GENERAL_INFO, DEFAULT_SEVA_CATALOG
from sheets.client import (
    TAB_CALL_LOGS,
    TAB_CALLBACKS,
    TAB_CATALOG,
    TAB_DASHBOARD,
    TAB_GENERAL_INFO,
    TAB_REQUESTS,
    TAB_TODAY,
    TAB_TOMORROW,
    get_sheets_client,
)

logger = setup_logging("sheets.setup")

HEADERS: dict[str, list[str]] = {
    TAB_CATALOG: [
        "seva_id", "सेवा नाम", "समय", "अवधि", "दक्षिणा/शुल्क",
        "प्रति दिन सीमा", "अग्रिम दिन", "ज़रूरी दस्तावेज़", "ड्रेस कोड",
        "नियम/निर्देश", "सक्रिय",
    ],
    TAB_GENERAL_INFO: ["विषय", "जानकारी"],
    TAB_REQUESTS: [
        "ID", "समय", "नाम", "फ़ोन", "शहर", "सेवा", "तारीख", "व्यक्ति",
        "विवरण", "तात्कालिकता", "स्थानीय/बाहरी", "पुराना भक्त",
        "स्थिति", "टिप्पणी", "call_id",
    ],
    TAB_TODAY: [
        "ID", "समय", "नाम", "फ़ोन", "शहर", "सेवा", "तारीख", "व्यक्ति",
        "विवरण", "तात्कालिकता", "स्थानीय/बाहरी", "पुराना भक्त",
        "स्थिति", "टिप्पणी", "call_id",
    ],
    TAB_TOMORROW: [
        "ID", "समय", "नाम", "फ़ोन", "शहर", "सेवा", "तारीख", "व्यक्ति",
        "विवरण", "तात्कालिकता", "स्थानीय/बाहरी", "पुराना भक्त",
        "स्थिति", "टिप्पणी", "call_id",
    ],
    TAB_CALLBACKS: [
        "ID", "समय", "फ़ोन", "नाम", "प्रश्न सारांश", "कारण", "स्थिति", "call_id",
    ],
    TAB_CALL_LOGS: [
        "call_id", "शुरू", "अवधि (sec)", "फ़ोन", "भाषा", "विषय", "सारांश",
        "अनुमानित लागत ₹", "p50 (ms)", "p90 (ms)", "रुकावट", "दोहराव", "अधूरा कॉल",
    ],
    TAB_DASHBOARD: ["मीट्रिक", "मान", "विवरण"],
}

STATUS_COLORS = [
    ("लंबित", {"red": 1.0, "green": 0.95, "blue": 0.70}),   # Yellow
    ("पक्का", {"red": 0.80, "green": 0.94, "blue": 0.82}),   # Green
    ("रद्द", {"red": 0.98, "green": 0.80, "blue": 0.80}),    # Red
    ("कॉलबैक", {"red": 1.0, "green": 0.87, "blue": 0.72}),  # Orange
    ("पूर्ण", {"red": 0.88, "green": 0.88, "blue": 0.90}),   # Grey
]


def _ensure_worksheet(ss: gspread.Spreadsheet, title: str, cols: int) -> gspread.Worksheet:
    try:
        ws = ss.worksheet(title)
    except gspread.WorksheetNotFound:
        ws = ss.add_worksheet(title=title, rows=1000, cols=max(cols, 15))
    return ws


def _setup_sync(seed_if_empty: bool = True) -> dict[str, Any]:
    client = get_sheets_client()
    ss = client._connect_sync()

    worksheets: dict[str, gspread.Worksheet] = {}
    batch_requests: list[dict[str, Any]] = []

    for title, header in HEADERS.items():
        ws = _ensure_worksheet(ss, title, len(header))
        worksheets[title] = ws

        # Write headers idempotently
        existing_row1 = ws.row_values(1)
        if existing_row1 != header:
            ws.update(range_name="A1", values=[header], value_input_option="USER_ENTERED")

        # Freeze row 1 + bold + font size 12
        batch_requests.append(
            {
                "updateSheetProperties": {
                    "properties": {
                        "sheetId": ws.id,
                        "gridProperties": {"frozenRowCount": 1},
                    },
                    "fields": "gridProperties.frozenRowCount",
                }
            }
        )
        batch_requests.append(
            {
                "repeatCell": {
                    "range": {
                        "sheetId": ws.id,
                        "startRowIndex": 0,
                        "endRowIndex": 1,
                        "startColumnIndex": 0,
                        "endColumnIndex": len(header),
                    },
                    "cell": {
                        "userEnteredFormat": {
                            "backgroundColor": {"red": 0.06, "green": 0.09, "blue": 0.16},
                            "textFormat": {
                                "bold": True,
                                "fontSize": 12,
                                "foregroundColor": {"red": 1.0, "green": 1.0, "blue": 1.0},
                            },
                        }
                    },
                    "fields": "userEnteredFormat(backgroundColor,textFormat)",
                }
            }
        )

    # Dropdown validation on सभी अनुरोध col M (index 12)
    req_ws = worksheets[TAB_REQUESTS]
    batch_requests.append(
        {
            "setDataValidation": {
                "range": {
                    "sheetId": req_ws.id,
                    "startRowIndex": 1,
                    "endRowIndex": 1000,
                    "startColumnIndex": 12,
                    "endColumnIndex": 13,
                },
                "rule": {
                    "condition": {
                        "type": "ONE_OF_LIST",
                        "values": [{"userEnteredValue": s} for s, _ in STATUS_COLORS],
                    },
                    "showCustomUi": True,
                    "strict": True,
                },
            }
        }
    )

    # Conditional formatting colors on सभी अनुरोध col M
    for status_label, rgb in STATUS_COLORS:
        batch_requests.append(
            {
                "addConditionalFormatRule": {
                    "rule": {
                        "ranges": [
                            {
                                "sheetId": req_ws.id,
                                "startRowIndex": 1,
                                "endRowIndex": 1000,
                                "startColumnIndex": 12,
                                "endColumnIndex": 13,
                            }
                        ],
                        "booleanRule": {
                            "condition": {
                                "type": "TEXT_EQ",
                                "values": [{"userEnteredValue": status_label}],
                            },
                            "format": {"backgroundColor": rgb, "textFormat": {"bold": True}},
                        },
                    },
                    "index": 0,
                }
            }
        )

    # Dropdown on कॉलबैक col G (index 6)
    cb_ws = worksheets[TAB_CALLBACKS]
    batch_requests.append(
        {
            "setDataValidation": {
                "range": {
                    "sheetId": cb_ws.id,
                    "startRowIndex": 1,
                    "endRowIndex": 1000,
                    "startColumnIndex": 6,
                    "endColumnIndex": 7,
                },
                "rule": {
                    "condition": {
                        "type": "ONE_OF_LIST",
                        "values": [
                            {"userEnteredValue": "लंबित"},
                            {"userEnteredValue": "हो गया"},
                        ],
                    },
                    "showCustomUi": True,
                    "strict": True,
                },
            }
        }
    )

    ss.batch_update({"requests": batch_requests})

    # Live QUERY formulas for आज की सूची & कल की सूची (row 2)
    worksheets[TAB_TODAY].update(
        range_name="A2",
        values=[
            [
                "=IFERROR(QUERY('सभी अनुरोध'!A2:O, "
                "\"select * where G = '\"&TEXT(TODAY(),\"yyyy-mm-dd\")&\"' and M = 'पक्का' order by F\", 0), "
                "\"आज के लिए कोई पक्का अनुरोध नहीं\")"
            ]
        ],
        value_input_option="USER_ENTERED",
    )
    worksheets[TAB_TOMORROW].update(
        range_name="A2",
        values=[
            [
                "=IFERROR(QUERY('सभी अनुरोध'!A2:O, "
                "\"select * where G = '\"&TEXT(TODAY()+1,\"yyyy-mm-dd\")&\"' and M = 'पक्का' order by F\", 0), "
                "\"कल के लिए कोई पक्का अनुरोध नहीं\")"
            ]
        ],
        value_input_option="USER_ENTERED",
    )

    # Formula-only डैशबोर्ड tab
    dashboard_rows = [
        ["आज के कुल कॉल", "=COUNTIF('कॉल लॉग'!B2:B, TEXT(TODAY(),\"yyyy-mm-dd\")&\"*\")", "आज प्राप्त कॉल"],
        ["पिछले 7 दिन के कॉल", "=COUNTIFS('कॉल लॉग'!B2:B, \">=\"&TEXT(TODAY()-7,\"yyyy-mm-dd\"))", "7-दिवसीय कॉल वॉल्यूम"],
        ["कुल अनुरोध", "=COUNTA('सभी अनुरोध'!A2:A)", "सभी दर्ज सेवा अनुरोध"],
        ["लंबित अनुरोध", "=COUNTIF('सभी अनुरोध'!M2:M, \"लंबित\")", "टीम पुष्टि प्रतीक्षारत"],
        ["पक्का अनुरोध", "=COUNTIF('सभी अनुरोध'!M2:M, \"पक्का\")", "पुष्टित सेवाएँ"],
        ["पूर्ण सेवाएँ", "=COUNTIF('सभी अनुरोध'!M2:M, \"पूर्ण\")", "संपन्न सेवाएँ"],
        ["रद्द अनुरोध", "=COUNTIF('सभी अनुरोध'!M2:M, \"रद्द\")", "निरस्त अनुरोध"],
        ["लंबित कॉलबैक", "=COUNTIF('कॉलबैक'!G2:G, \"लंबित\")", "टीम द्वारा कॉल शेष"],
        ["कुल अनुमानित लागत (₹)", "=ROUND(SUM('कॉल लॉग'!H2:H), 2)", "AI + टेलीफ़ोनी लागत"],
        ["", "", ""],
        ["--- फ़नल रूपांतरण (Funnel) ---", "संख्या", "रूपांतरण %"],
        ["1. कुल कॉल (Calls)", "=COUNTA('कॉल लॉग'!A2:A)", "100%"],
        ["2. जानकारी प्रश्न (Enquiries)", "=COUNTIF('कॉल लॉग'!F2:F, \"info\")", "=IF(B13=0,0,ROUND(B14/B13*100,1))&\"%\""],
        ["3. सेवा अनुरोध (Requests)", "=COUNTA('सभी अनुरोध'!A2:A)", "=IF(B13=0,0,ROUND(B15/B13*100,1))&\"%\""],
        ["4. पक्का (Confirmed)", "=COUNTIF('सभी अनुरोध'!M2:M, \"पक्का\")", "=IF(B15=0,0,ROUND(B16/B15*100,1))&\"%\""],
        ["5. पूर्ण (Completed)", "=COUNTIF('सभी अनुरोध'!M2:M, \"पूर्ण\")", "=IF(B16=0,0,ROUND(B17/B16*100,1))&\"%\""],
        ["", "", ""],
        ["--- सेवा-वार अनुरोध (COUNTIFS) ---", "कुल", "पक्का"],
    ]
    for idx, seva in enumerate(DEFAULT_SEVA_CATALOG):
        r_idx = 20 + idx
        dashboard_rows.append(
            [
                seva.seva_name,
                f"=COUNTIF('सभी अनुरोध'!F2:F, A{r_idx})",
                f"=COUNTIFS('सभी अनुरोध'!F2:F, A{r_idx}, 'सभी अनुरोध'!M2:M, \"पक्का\")",
            ]
        )

    worksheets[TAB_DASHBOARD].update(
        range_name="A2", values=dashboard_rows, value_input_option="USER_ENTERED"
    )

    # Seed catalog & general info only if empty
    seeded_sevas = 0
    if seed_if_empty:
        cat_ws = worksheets[TAB_CATALOG]
        if len(cat_ws.get_all_values()) <= 1:
            cat_ws.update(
                range_name="A2",
                values=[s.to_sheet_row() for s in DEFAULT_SEVA_CATALOG],
                value_input_option="USER_ENTERED",
            )
            seeded_sevas = len(DEFAULT_SEVA_CATALOG)

        gen_ws = worksheets[TAB_GENERAL_INFO]
        if len(gen_ws.get_all_values()) <= 1:
            gen_ws.update(
                range_name="A2",
                values=[g.to_sheet_row() for g in DEFAULT_GENERAL_INFO],
                value_input_option="USER_ENTERED",
            )

    logger.info("Google Sheet setup complete (%d tabs, %d seeded sevas)", len(HEADERS), seeded_sevas)
    return {"tabs": list(HEADERS.keys()), "seeded_sevas": seeded_sevas}


async def setup_spreadsheet(seed_if_empty: bool = True) -> dict[str, Any]:
    return await asyncio.to_thread(_setup_sync, seed_if_empty)


if __name__ == "__main__":
    result = asyncio.run(setup_spreadsheet(seed_if_empty=True))
    print("Setup complete:", result)
