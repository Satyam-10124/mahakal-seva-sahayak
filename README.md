# Mahakal Seva Sahayak — Hindi AI Voice Assistant (Ujjain)

24×7 Hindi/Hinglish/English AI voice assistant for Pandit ji's seva office in Ujjain.
Built with **Python 3.11 (async)**, **Pipecat**, **Sarvam AI (`saaras:v4` STT + `bulbul:v3` TTS + `sarvam-105b`)**, **FastAPI**, **Google Sheets (`gspread`)**, **SQLite write-ahead queue**, and **WhatsApp Cloud API / Telegram**.

---

## Key Safety, Human-Like Voice (P0) & Grounding Guarantees
- **Sub-800ms Latency Architecture:** 250ms VAD end-of-speech (`VAD_STOP_SECS=0.25`), streaming Sarvam STT/TTS, non-blocking async Sheets & WhatsApp writes via SQLite queue, and startup pre-cached audio clips (`greeting`, `जी, लिख रही हूँ…`, `एक सेकंड जी…`, `goodbye`) played automatically if any tool exceeds 300ms.
- **Human Turn-Taking & Barge-In:** Ignores backchannels (`हाँ`, `हम्म`, `जी`, `अच्छा`) and background temple bells (`< 2` words), waits on incomplete Hindi phrases (`"मैं 20 तारीख को…"`), and stops TTS within `< 200ms` on real interruptions.
- **Spoken-Hindi Normalization (`core/tts_normalize_hi.py`):** Converts `"4:00 AM"` → `"सुबह चार बजे"`, `"20/12"` → `"बीस दिसंबर"`, `"₹200"` → `"दो सौ रुपये"`, phones → grouped spoken Hindi digits (`"नौ-आठ-दो… छह-शून्य-एक…"`), and strips banned technical jargon (`booking ID`, `system`, `database`, `error`, `REQ-*`).
- **Persona "गौरी" (`AGENT_PERSONA_NAME`) + S2S A/B Flag:** Defaults to production `S2S_MODE=sarvam_pipeline` (`8kHz` telephony / `16kHz` WebRTC); set `S2S_MODE=gemini_live` to A/B test Gemini Live Speech-to-Speech.
- **Catalog-only answers & Human KPIs:** Never invents timings/dakshina/rules, never confirms bookings (`लंबित` only), masks phone numbers (`******4321`) in logs, and tracks per-turn `p50` (< 800ms), `p90` (< 1.3s), interruptions, repeats (< 10%), and mid-call hang-ups (< 5%) in `कॉल लॉग` & `GET /admin/stats`.

---

## Sensible Defaults Chosen
| Setting | Default | Why |
|---|---|---|
| `SARVAM_STT_MODEL` | `saaras:v4` | Sarvam deprecated older `saarika` names; `saaras:v4` handles auto `hi-IN`/`en-IN` streaming |
| `SARVAM_TTS_MODEL` | `bulbul:v3` | Sarvam deprecated `bulbul:v2`; `bulbul:v3` with speaker `shubh` & pace `0.9` gives warm Hindi speech |
| `SARVAM_LLM_MODEL` | `sarvam-105b` | Sarvam deprecated `sarvam-m`; `sarvam-105b` is the current chat/tool-calling model (set `LLM_PROVIDER=GEMINI` for Gemini 2.5 Flash) |
| `CATALOG_CACHE_TTL_SEC` | `300` (5 min) | Guarantees staff edits in `सेवा सूची` propagate within ≤ 5 min without hitting Sheets rate limits |
| `TTS_PACE` | `0.9` | Slow, respectful Hindi cadence for phone callers |

---

## How to Run & Test — Phase by Phase (P1 → P6)

### Setup (Python 3.11)
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill SARVAM_API_KEY, GEMINI_API_KEY (if LLM_PROVIDER=GEMINI), SHEET_ID, etc.
```

---

### Phase 1: Google Sheets Setup, Seeding & Unit Tests
1. Create a blank Google Spreadsheet, share it (Editor) with your Service Account email, save JSON to `./creds/sa.json`, and set `SHEET_ID` in `.env`.
2. Initialize all 8 Hindi tabs (`सेवा सूची`, `सामान्य जानकारी`, `सभी अनुरोध`, `आज की सूची`, `कल की सूची`, `कॉलबैक`, `कॉल लॉग`, `डैशबोर्ड`) with dropdowns, conditional colors, `TODAY()` queries, and formulas:
   ```bash
   python -m sheets.setup_sheet
   # Or run seed script (works offline into SQLite cache too):
   python scripts/seed_catalog.py
   ```
3. Run the automated test suite (verifies Hindi date parser + all 10 PRD acceptance tests):
   ```bash
   pytest -v
   ```

---

### Phase 2: Text-Mode Conversation Simulator (Terminal Demo)
Test the full Q&A → slot-filling → digit-by-digit read-back → correction → `create_request` → WhatsApp alert flow directly in terminal:
```bash
# Run automated 2-minute demo script:
python tests/simulate_call.py --demo-script

# Or talk interactively in Hindi/Hinglish/English:
python tests/simulate_call.py --phone 9826012345
```
*(Add `--offline` to force deterministic local mode without consuming LLM credits, or `--http` to route tool calls through a running FastAPI server.)*

---

### Phase 3: Pipecat Voice on Browser WebRTC (Laptop Mic Demo)
1. Start both the FastAPI backend (`:8000`) and WebRTC voice agent (`:8001`):
   ```bash
   chmod +x scripts/run_local.sh
   ./scripts/run_local.sh webrtc
   ```
2. Open `http://localhost:8001` in Chrome/Edge, click **Start Call**, and speak in Hindi (e.g., *"भस्म आरती का समय और ड्रेस कोड क्या है?"*).
3. Watch requests appear live in `सभी अनुरोध` and check live stats at `http://localhost:8000/admin/stats`.

---

### Phase 4: Notifications, Apps Script Status Confirmation & Daily 8 AM Summary
1. **Apps Script (`apps_script/onEdit.gs`):**
   - Open your Google Sheet → **Extensions → Apps Script** → paste `apps_script/onEdit.gs`.
   - In **Project Settings → Script Properties**, add:
     - `API_NOTIFY_URL` = `https://<your-vps-domain>/notify/status`
     - `APPS_SCRIPT_SECRET` = `<exact APPS_SCRIPT_SECRET from .env>`
   - Under **Triggers → Add Trigger**, attach `handleStatusEdit` to **From spreadsheet → On edit**.
2. **Test HMAC webhook & daily summary locally:**
   ```bash
   curl -X POST http://127.0.0.1:8000/admin/trigger-daily-summary \
     -H "X-Internal-Token: $INTERNAL_TOOL_TOKEN"
   ```
3. **WhatsApp vs Telegram:** Set `NOTIFY_CHANNEL=whatsapp` (uses `TEAM_NUMBERS` + templates in [`notify/templates.md`](notify/templates.md)) or `NOTIFY_CHANNEL=telegram` (`TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`) for instant team group delivery.

---

### Phase 5: Live Phone Calls — Twilio (Demo) & Exotel (India Production)
- **Twilio Demo:**
  ```bash
  ./scripts/run_local.sh twilio
  ```
  Expose port `8001` over HTTPS (Caddy/Nginx/ngrok) and set your Twilio Voice Webhook URL to `https://<domain>/twiml` (`POST`).
- **Exotel Production (India `+91`):**
  ```bash
  ./scripts/run_local.sh exotel
  ```
  Configure your Exotel Voicebot / AgentStream applet WebSocket URL to `wss://<domain>/ws/exotel` (8kHz PCM16).

---

### Phase 6: Hardening, Queue Retry & Mumbai VPS Docker Deployment
1. On your Mumbai VPS (2 vCPU / 4 GB RAM, Ubuntu + Docker Compose):
   ```bash
   git clone <repo> && cd mahakal-seva-sahayak
   cp .env.example .env   # Fill production keys
   mkdir -p creds data    # Upload creds/sa.json
   VOICE_TRANSPORT=exotel docker compose up -d --build
   ```
2. Put **Caddy** or **Nginx** in front with TLS (`https://` for `:8000` API/Apps Script webhook, `wss://` for `:8001` telephony stream).
3. Useful operations commands:
   ```bash
   curl http://127.0.0.1:8000/admin/health
   curl http://127.0.0.1:8000/admin/stats
   python scripts/demo_reset.py   # Requires DEMO=1
   ```
