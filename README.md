# Mai — Culturally Aware Thai ⇄ English Translator

**Mai** is a real-time, culturally aware Thai ⇄ English translation, cultural coaching, and broken-translation decoding web app powered by Google's Gemini API (`google-genai`) and a Python FastAPI backend.

It preserves Thai zero-pronouns (pro-drop), emotional tone particles (`นะ`, `จ้ะ`, `จ๋า`, `ค่ะ/ครับ`, `สิ`, `อืม`, `หือ`), Isaan dialect (`ภาษาอีสาน`), and informal chat slang (`555`, `ได้`, `รักนะ`, `ไม่เป็นไร`, `เกรงใจ`), with adaptive conversation memory and full bilingual **English / ไทย** UI parity.

## Project Structure

```text
mai-translator/
├── app/
│   ├── __init__.py
│   ├── config.py             # Pydantic Settings env validation
│   ├── context.py            # Adaptive 3-tier conversation context memory with time-gap markers
│   ├── main.py               # FastAPI entry point (/api/web, /api/dialect, /api/model, /api/context, /)
│   ├── parser.py             # Thai/English script & laugh auto-detection
│   ├── translator.py         # Gemini Flash translation, explanation & bi-directional decode engine
│   ├── prompts.py            # Cultural system instructions, Isaan addenda & decode guardrails
│   └── static/
│       ├── index.html        # Standalone bilingual EN/TH Web UI (Translate, Explain, Decode)
│       ├── mai-logo.svg      # Vector horizontal brand logo
│       ├── mai-icon.svg      # Vector squircle icon & favicon
│       └── mai-logo-mono.svg # Monochrome flat cutout vector logo
├── deploy/                   # Home server & nginx reverse-proxy deployment scripts
├── tests/                    # Google absltest unit test suite
├── .env.example
├── requirements.txt
├── requirements-dev.txt
├── Dockerfile
├── mai.service               # systemd unit for Python FastAPI backend
├── LICENSE
└── README.md
```

## Quick Start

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
   - Web UI: `http://localhost:8000/` (auto-detects browser language or switch via `EN | ไทย` / `?lang=th`)
   - Health check: `http://localhost:8000/health`

## Features

- **Translate (`แปลภาษา`):** Auto-detects Thai (including `555!`) vs. English or lets you force target language, appending `💡 Note:` / `💡 หมายเหตุ:` for cultural nuances and localized tone badges in your UI language. Includes one-tap **Copy** and **Copy + note** chips.
- **Explain (`อธิบายความหมาย`):** Breaks down idioms, emotional particles, slang, and cultural subtext in English or Thai with practical reply examples.
- **Bi-Directional Decode (`แกะคำแปลเพี้ยน`):** Paste a confusing machine-translated English message (from Thai) *or* confusing Thai message (from English) to reconstruct the likely original phrasing with calibrated confidence (`High` / `Possible` / `Uncertain`) and a polite check-in reply chip when uncertain.
- **Isaan Dialect Toggle (`ภาษาอีสาน`):** Switch per chat in the Web UI or via `GET`/`POST /api/dialect` (or set `ISAAN_DIALECT_ENABLED=true` in `.env`).
- **Runtime Model Selector (`โมเดล`):** Switch per chat between **Fast** (`gemini-3.5-flash-lite`), **Balanced** (`gemini-3.5-flash`, `thinking_level=minimal`), and **High Quality** (`gemini-3.8-flash`, `thinking_level=low`) in the Web UI or via `GET`/`POST /api/model`.
- **Adaptive Context Memory (`ความจำ`):** Automatically tracks speaker roles (`Me` / `Partner`), quote replies, time gaps, and rolling summaries in your UI language. Inspect or clear via the **Memory** drawer or `GET /api/context` / `POST /api/context/reset`.
- **Optional API Auth:** Set `MAI_API_KEY` in `.env` to require `X-API-Key` authentication on `/api/*` endpoints.

## Running Unit Tests

```bash
pip install -r requirements-dev.txt
python3 -m unittest discover -s tests -v
```

## Deployment (`systemd`)

Run the idempotent deployment script on your server:

```bash
sudo ./deploy/deploy-nordrassil.sh
```

## License

This project is licensed under the [MIT License](LICENSE).
