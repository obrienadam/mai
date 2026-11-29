# Mai — Culturally Aware Thai ⇄ English WhatsApp Translator

**Mai** is a real-time FastAPI + Twilio WhatsApp translation assistant powered by Google's `gemini-3.8-flash` via the official `google-genai` SDK. It translates bi-directionally between Thai and English while preserving Thai zero-pronouns (pro-drop), emotional tone particles (`นะ`, `จ้ะ`, `จ๋า`, `ค่ะ/ครับ`, `สิ`), and informal chat slang (`555`, `ได้`, `รักนะ`).

## Project Structure

```text
mai-translator/
├── app/
│   ├── __init__.py
│   ├── config.py             # Pydantic Settings env validation & address normalization
│   ├── main.py               # FastAPI entry point & /webhook/whatsapp router
│   ├── parser.py             # @Mai / @ใหม่ handle & command language router
│   ├── translator.py         # Gemini Flash translation & explanation engine
│   ├── prompts.py            # Cultural system instructions & linguistic rules
│   └── static/
│       └── index.html        # Self-contained manual testing web UI
├── tests/                    # Google absltest unit test suite
│   ├── __init__.py
│   ├── test_config.py
│   ├── test_main.py
│   ├── test_parser.py
│   └── test_translator.py
├── .env.example
├── requirements.txt
├── requirements-dev.txt
├── Dockerfile
├── mai.service               # Linux systemd daemon service
└── README.md
```

## Quick Start (Local Development)

1. **Create a virtual environment and install dependencies:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   ```bash
   cp .env.example .env
   # Edit .env with your Twilio credentials, WhatsApp sender number, and Gemini API key
   ```

3. **Run the FastAPI server:**
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
   ```
   Verify the service is healthy at `http://localhost:8000/health`, or open the built-in manual test console at `http://localhost:8000/` (`POST /api/test`) to test translations and commands interactively in the browser without Twilio.

## Exposing the Webhook (Tunneling + Twilio Sandbox)

Twilio needs a public HTTPS URL to deliver incoming WhatsApp webhooks to `/webhook/whatsapp`.

### Option A: Cloudflare Tunnel (Recommended for Home Servers)
1. Install `cloudflared` and run an ephemeral tunnel for testing:
   ```bash
   cloudflared tunnel --url http://localhost:8000
   ```
   *(For persistent home server setups, configure a named tunnel pointing to `http://localhost:8000` and set `PUBLIC_BASE_URL` + `VALIDATE_TWILIO_SIGNATURE=true` in `.env`.)*

### Option B: ngrok
1. Run ngrok on port `8000`:
   ```bash
   ngrok http 8000
   ```

### Configure Twilio WhatsApp Sandbox
1. Open the **Twilio Console → Messaging → Try it out → Send a WhatsApp message**.
2. Send the sandbox join code (e.g., `join <two-words>`) from WhatsApp to your `TWILIO_WHATSAPP_NUMBER` (`whatsapp:+14155238886`).
3. Under **Sandbox Settings → When a message comes in**, set the webhook URL to:
   ```text
   https://<your-tunnel-domain>/webhook/whatsapp
   ```
   Method: `HTTP POST`.

## Usage & Commands

Routing and output language are determined dynamically from the command or handle—no hardcoded sender phone numbers are required:

- **Direct Handle Translation:**
  - `@Mai <text>` → translates into **English** (Thai → English), appending `💡 Note:` when a cultural nuance is detected.
  - `@ใหม่ <text>` → translates into **Thai** (English → Thai) with warm couple pronouns and polite softening particles.
- **Explicit Command Override (works with either handle):**
  - `@Mai translate <text>` or `@ใหม่ translate <text>` → outputs **English**.
  - `@Mai แปล <text>` or `@ใหม่ แปล <text>` → outputs **Thai**.
- **Bare Messages (no handle):**
  - Thai text auto-routes to English; English text auto-routes to Thai.
- **Cultural Coaching (`explain` / `อธิบาย`):**
  - `@Mai explain <text>` or `@ใหม่ explain <text>` → cultural & linguistic explanation in **English**.
  - `@Mai อธิบาย <text>` or `@ใหม่ อธิบาย <text>` → cultural & linguistic explanation in **Thai**.
- **Command Reference (`help` / Thai equivalents):**
  - `@Mai help` or `@ใหม่ help` → shows the command reference in **English**.
  - `@ใหม่ ช่วย` / `@ใหม่ ช่วยเหลือ` / `@ใหม่ ช่วยด้วย` / `@ใหม่ วิธีใช้` (also works with `@Mai`) → shows the command reference in **Thai**.

## Running Unit Tests

Install development/test dependencies (`absl-py` and `httpx`) and run the Google `absltest` suite:

```bash
pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -v
```

## Deployment

### Docker
```bash
docker build -t mai-translator .
docker run -d --name mai-translator --env-file .env -p 8000:8000 --restart unless-stopped mai-translator
```

### Linux `systemd` Daemon
1. Copy the repository to `/opt/mai-translator`, create `/opt/mai-translator/.venv`, and install `requirements.txt`.
2. Create a dedicated system user and place your `.env` in `/opt/mai-translator/.env`:
   ```bash
   sudo useradd --system --no-create-home --shell /usr/sbin/nologin mai
   sudo chown -R mai:mai /opt/mai-translator
   ```
3. Install and enable the unit file:
   ```bash
   sudo cp mai.service /etc/systemd/system/mai.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now mai
   sudo journalctl -u mai -f
   ```
