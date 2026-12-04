# Mai — Culturally Aware Thai ⇄ English WhatsApp Group Translator

**Mai** is a real-time, culturally aware Thai ⇄ English WhatsApp translation and coaching assistant powered by Google's Gemini API (`google-genai`, model configurable via `.env`), a Python FastAPI backend, and a lightweight Node.js `@whiskeysockets/baileys` WhatsApp Web bridge.

It preserves Thai zero-pronouns (pro-drop), emotional tone particles (`นะ`, `จ้ะ`, `จ๋า`, `ค่ะ/ครับ`, `สิ`), and informal chat slang (`555`, `ได้`, `รักนะ`, `ไม่เป็นไร`, `เกรงใจ`), and works in **real WhatsApp group chats** with **swipe-to-reply quoting** and **automatic bilingual group welcome messages**.

## Project Structure

```text
mai-translator/
├── app/
│   ├── __init__.py
│   ├── config.py             # Pydantic Settings env validation
│   ├── context.py            # Adaptive 3-tier conversation context memory
│   ├── main.py               # FastAPI entry point (/api/message, /api/web, /api/dialect, /api/model, /api/context, /)
│   ├── parser.py             # @Mai / @ใหม่ handle, command, Isaan toggle & quoted-reply parser
│   ├── translator.py         # Gemini Flash translation & explanation engine
│   ├── prompts.py            # Cultural system instructions, Isaan addenda & few-shot examples
│   └── static/
│       ├── index.html        # Standalone menu-driven web UI with context & dialect controls
│       ├── mai-logo.svg      # Vector horizontal brand logo
│       ├── mai-icon.svg      # Vector squircle icon & favicon
│       └── mai-logo-mono.svg # Monochrome flat cutout vector logo
├── bridge/
│   ├── package.json          # Baileys WhatsApp Web bridge dependencies & test scripts
│   ├── tsconfig.json
│   ├── src/
│   │   ├── helpers.ts        # Multi-layer unwrap, LID/phone mention & backoff helpers
│   │   └── index.ts          # QR-code WhatsApp Web socket, group welcome & message relay
│   └── test/
│       └── helpers.test.ts   # Node unit tests for bridge helpers
├── tests/                    # Google absltest unit test suite
├── .env.example
├── requirements.txt
├── requirements-dev.txt
├── Dockerfile
├── mai.service               # systemd unit for Python FastAPI backend
├── mai-bridge.service        # systemd unit for Node.js Baileys bridge
├── LICENSE
└── README.md
```

## Quick Start

### 1. Python Translation Backend

1. **Create a virtual environment and install dependencies:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   ```bash
   cp .env.example .env
   # Add your GEMINI_API_KEY in .env
   ```

3. **Run the FastAPI server:**
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
   ```
   - Health check: `http://localhost:8000/health`
   - Manual test console (supports swipe-to-reply quotes and group-mode simulation): `http://localhost:8000/`

### 2. Tello eSIM + Baileys WhatsApp Bridge

1. Activate a real mobile number (for example, a **Tello $5/month** custom eSIM with unlimited texts) on a secondary eSIM slot.
2. Install **WhatsApp Business** on your phone (runs alongside your personal WhatsApp) and register the Tello number.
3. Start the Baileys bridge (requires Node.js 20+):
   ```bash
   cd bridge
   npm install
   npm run dev
   ```
4. Scan the terminal QR code from **WhatsApp Business → Linked Devices**.
5. Add Mai's number to any WhatsApp group chat—she will automatically post a bilingual welcome message.

## Usage & Commands

- **Group chats:** Mai stays silent on regular conversation (recording passive context per chat) and activates whenever someone mentions **`@Mai`** or **`@ใหม่`** (at the start, inline, or via WhatsApp's native `@` mention menu, including `@lid` privacy mentions).
- **Swipe-to-Reply Quoting:** Swipe-reply to any message in a group and send just `@Mai`, `@ใหม่`, `@Mai explain`, or `@ใหม่ อธิบาย`—Mai translates or explains the quoted message automatically while preserving the original speaker in context.
- **Auto-Detected Translation:**
  - `@Mai <text>` or `@ใหม่ <ข้อความ>` → auto-detects Thai (including `555!`) vs. English and translates into the other language, appending `💡 Note:` / `💡 หมายเหตุ:` when a cultural nuance is detected.
- **Explicit Target Language Override:**
  - `@Mai to en <text>` / `@Mai translate to english <text>` / `@ใหม่ แปลเป็นอังกฤษ <ข้อความ>` → forces **English**.
  - `@Mai to thai <text>` / `@Mai translate to thai <text>` / `@ใหม่ แปลเป็นไทย <ข้อความ>` → forces **Thai**.
- **Cultural Coaching (`explain` / `อธิบาย`):**
  - `@Mai explain [text]` or `@ใหม่ explain [text]` → cultural & linguistic explanation in **English**.
  - `@Mai อธิบาย [text]` or `@ใหม่ อธิบาย [text]` → cultural & linguistic explanation in **Thai**.
- **Broken Machine-Translation Decode (`decode` / `แกะคำแปล`):**
  - `@Mai decode [text]` (or swipe-reply to a confusing English message, or use the **Decode** tab in the Web UI) → reconstructs likely original Thai, gives a context-aware natural English reading with calibrated confidence (`High` / `Possible` / `Uncertain`), and suggests a polite Thai check-in when uncertain.
- **Isaan Dialect Toggle (`isaan` / `อีสาน`):**
  - `@Mai isaan on` / `@Mai isaan off` / `@Mai isaan toggle` / `@Mai isaan status` → toggle **Isaan (Northeastern Thai / ภาษาอีสาน)** dialect translations per chat (or set `ISAAN_DIALECT_ENABLED=true` in `.env` for a global default).
  - `@ใหม่ อีสาน เปิด` / `@ใหม่ อีสาน ปิด` / `@ใหม่ อีสาน` → Thai equivalents to enable, disable, or check Isaan dialect mode.
- **Runtime Model Selector (`model` / `โมเดล`):**
  - `@Mai model fast` / `balanced` / `quality` / `status` (or `@ใหม่ โมเดล เร็ว` / `สมดุล` / `คุณภาพสูง`) → switch per chat between **Fast** (`gemini-3.5-flash-lite`), **Balanced** (`gemini-3.5-flash`, `thinking_level=minimal`), and **High Quality** (`gemini-3.8-flash`, `thinking_level=low`). Also selectable in the Web UI toolbar or via `GET`/`POST /api/model`.
- **Command Reference (`help` / Thai equivalents):**
  - `@Mai help` or `@ใหม่ help` → shows the command reference in **English**.
  - `@ใหม่ ช่วย` / `@ใหม่ ช่วยเหลือ` / `@ใหม่ ช่วยด้วย` / `@ใหม่ วิธีใช้` → shows the command reference in **Thai**.
- **Adaptive Context & Optional API Auth:**
  - Inspect or clear per-chat memory via `GET /api/context?chat_id=...` and `POST /api/context/reset`, or directly in the web console's **Memory** drawer.
  - Set `MAI_API_KEY` in `.env` to require `X-API-Key` authentication on `/api/*` endpoints (automatically forwarded by the Baileys bridge).

## Running Unit Tests

Install development/test dependencies (`absl-py` and `httpx`) and run both the Python (`absltest`) and TypeScript bridge test suites:

```bash
pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -v
cd bridge && npm run build && npm test
```

## Deployment (Home Server `systemd`)

1. Copy the repository to `/opt/mai-translator`, create `.venv` and install `requirements.txt`, and build the Node.js bridge (`cd /opt/mai-translator/bridge && npm ci && npm run build`).
2. Create a dedicated system user and place your `.env` in `/opt/mai-translator/.env`:
   ```bash
   sudo useradd --system --no-create-home --shell /usr/sbin/nologin mai
   sudo chown -R mai:mai /opt/mai-translator
   ```
3. Install and enable both units:
   ```bash
   sudo cp mai.service mai-bridge.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now mai mai-bridge
   sudo journalctl -u mai -u mai-bridge -f
   ```

## License

This project is licensed under the [MIT License](LICENSE).
