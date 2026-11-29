# Mai — Culturally Aware Thai ⇄ English WhatsApp Group Translator

**Mai** is a real-time, culturally aware Thai ⇄ English WhatsApp translation and coaching assistant powered by Google's Gemini API (`google-genai`, model configurable via `.env`), a Python FastAPI backend, and a lightweight Node.js `@whiskeysockets/baileys` WhatsApp Web bridge.

It preserves Thai zero-pronouns (pro-drop), emotional tone particles (`นะ`, `จ้ะ`, `จ๋า`, `ค่ะ/ครับ`, `สิ`), and informal chat slang (`555`, `ได้`, `รักนะ`, `ไม่เป็นไร`, `เกรงใจ`), and works in **real WhatsApp group chats** with **swipe-to-reply quoting** and **automatic bilingual group welcome messages**.

## Project Structure

```text
mai-translator/
├── app/
│   ├── __init__.py
│   ├── config.py             # Pydantic Settings env validation
│   ├── main.py               # FastAPI entry point (/api/message, /api/welcome, /api/test, /)
│   ├── parser.py             # @Mai / @ใหม่ handle, command, group filter & quoted-reply parser
│   ├── translator.py         # Gemini Flash translation & explanation engine
│   ├── prompts.py            # Cultural system instructions, few-shot examples & rules
│   └── static/
│       └── index.html        # Self-contained manual testing web UI
├── bridge/
│   ├── package.json          # Baileys WhatsApp Web bridge dependencies
│   ├── tsconfig.json
│   └── src/index.ts          # QR-code WhatsApp Web socket, group join welcome & message relay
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

- **Group chats:** Mai stays silent on regular conversation and activates whenever someone starts a message with **`@Mai`**, **`@ใหม่`**, or picks Mai from WhatsApp's native `@` mention menu.
- **Swipe-to-Reply Quoting:** Swipe-reply to any message in a group and send just `@Mai`, `@ใหม่`, `@Mai explain`, or `@ใหม่ อธิบาย`—Mai translates or explains the quoted message automatically.
- **Direct Handle Translation:**
  - `@Mai <text>` → translates into **English** (Thai → English), appending `💡 Note:` when a cultural nuance is detected.
  - `@ใหม่ <text>` → translates into **Thai** (English → Thai), appending `💡 หมายเหตุ:` if an English idiom was adapted.
- **Explicit Command Override (works with either handle):**
  - `@Mai translate <text>` or `@ใหม่ translate <text>` → outputs **English**.
  - `@Mai แปล <text>` or `@ใหม่ แปล <text>` → outputs **Thai**.
- **Cultural Coaching (`explain` / `อธิบาย`):**
  - `@Mai explain [text]` or `@ใหม่ explain [text]` → cultural & linguistic explanation in **English**.
  - `@Mai อธิบาย [text]` or `@ใหม่ อธิบาย [text]` → cultural & linguistic explanation in **Thai**.
- **Command Reference (`help` / Thai equivalents):**
  - `@Mai help` or `@ใหม่ help` → shows the command reference in **English**.
  - `@ใหม่ ช่วย` / `@ใหม่ ช่วยเหลือ` / `@ใหม่ ช่วยด้วย` / `@ใหม่ วิธีใช้` → shows the command reference in **Thai**.

## Running Unit Tests

Install development/test dependencies (`absl-py` and `httpx`) and run the Google `absltest` suite:

```bash
pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -v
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
