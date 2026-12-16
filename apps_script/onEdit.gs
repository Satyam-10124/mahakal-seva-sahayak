/**
 * Mahakal Seva Sahayak — Google Sheets Installable onEdit Trigger
 *
 * Watches tab "सभी अनुरोध", Column M (13 = "स्थिति").
 * When staff change status to "पक्का" or "रद्द", signs payload with HMAC-SHA256
 * and POSTs to FastAPI endpoint POST /notify/status.
 *
 * SETUP INSTRUCTIONS:
 * 1. Open your Google Sheet -> Extensions -> Apps Script.
 * 2. Paste this file into Code.gs and save.
 * 3. Go to Project Settings -> Script Properties and add:
 *      - API_NOTIFY_URL = https://your-vps-domain.com/notify/status
 *      - APPS_SCRIPT_SECRET = <same value as APPS_SCRIPT_SECRET in .env>
 * 4. Go to Triggers (clock icon) -> Add Trigger:
 *      - Function: handleStatusEdit
 *      - Event source: From spreadsheet
 *      - Event type: On edit
 *    (Must be an INSTALLABLE trigger so UrlFetchApp is permitted!)
 */

var REQUESTS_SHEET_NAME = "सभी अनुरोध";
var STATUS_COLUMN = 13; // Column M ("स्थिति")

function computeHmacSha256Hex(payloadStr, secret) {
  var rawSig = Utilities.computeHmacSha256Signature(
    payloadStr,
    secret,
    Utilities.Charset.UTF_8
  );
  return rawSig
    .map(function (b) {
      var v = b < 0 ? b + 256 : b;
      return ("0" + v.toString(16)).slice(-2);
    })
    .join("");
}

function handleStatusEdit(e) {
  if (!e || !e.range) return;

  var sheet = e.range.getSheet();
  if (sheet.getName() !== REQUESTS_SHEET_NAME) return;

  var col = e.range.getColumn();
  var row = e.range.getRow();
  if (col !== STATUS_COLUMN || row <= 1) return;

  var newStatus = String(e.value || sheet.getRange(row, STATUS_COLUMN).getValue()).trim();
  if (newStatus !== "पक्का" && newStatus !== "रद्द") {
    return;
  }

  var props = PropertiesService.getScriptProperties();
  var url = props.getProperty("API_NOTIFY_URL");
  var secret = props.getProperty("APPS_SCRIPT_SECRET");
  if (!url || !secret) {
    Logger.log("Missing API_NOTIFY_URL or APPS_SCRIPT_SECRET in Script Properties.");
    return;
  }

  // Row A:O = [ID, समय, नाम, फ़ोन, शहर, सेवा, तारीख, व्यक्ति, विवरण, तात्कालिकता, स्थानीय/बाहरी, पुराना भक्त, स्थिति, टिप्पणी, call_id]
  var rowValues = sheet.getRange(row, 1, 1, 15).getValues()[0];
  var payload = {
    request_id: String(rowValues[0] || "").trim(),
    name: String(rowValues[2] || "").trim(),
    phone: String(rowValues[3] || "").trim(),
    seva_name: String(rowValues[5] || "").trim(),
    date_iso:
      rowValues[6] instanceof Date
        ? Utilities.formatDate(rowValues[6], "Asia/Kolkata", "yyyy-MM-dd")
        : String(rowValues[6] || "").trim(),
    persons: Number(rowValues[7] || 1),
    old_status: String(e.oldValue || "").trim(),
    new_status: newStatus,
    remarks: String(rowValues[13] || "").trim(),
    edited_at: new Date().toISOString(),
  };

  if (!payload.phone || !payload.request_id) return;

  var body = JSON.stringify(payload);
  var signature = computeHmacSha256Hex(body, secret);

  var options = {
    method: "post",
    contentType: "application/json",
    payload: body,
    headers: {
      "X-Signature": "sha256=" + signature,
    },
    muteHttpExceptions: true,
  };

  var resp = UrlFetchApp.fetch(url, options);
  Logger.log("Status webhook HTTP " + resp.getResponseCode() + ": " + resp.getContentText());
}
