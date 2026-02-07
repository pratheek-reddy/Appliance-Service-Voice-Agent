# SHS Agent (FastAPI)

Appliance voice agent with LLM-guided troubleshooting and technician scheduling.

## Setup (Local)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install ".[dev]"
```

Run the API:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://127.0.0.1:8000/docs`.

## Docker Compose (Recommended)

### 1) Create `.env`

You can either copy the template and edit it:

```bash
cp .env.example .env
```

Or create it directly:

```bash
cat > .env <<'EOF'
SHS_OPENAI_API_KEY=YOUR_OPENAI_KEY
SHS_DEEPGRAM_API_KEY=YOUR_DEEPGRAM_KEY
SHS_TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxx
SHS_TWILIO_AUTH_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
SHS_TWILIO_PHONE_NUMBER_SID=PNxxxxxxxxxxxxxxxxxxxxxxxxxxxx
NGROK_AUTHTOKEN=YOUR_NGROK_TOKEN

# Optional (defaults are fine)
SHS_API_KEY=dev-api-key
SHS_ADMIN_API_KEY=dev-admin-key
SHS_REPOSITORY_BACKEND=postgres
SHS_DATABASE_URL=postgresql://postgres:postgres@db:5432/shs_agent
SHS_SEED_DEMO_DATA=true
EOF
```

### 2) Build and run

```bash
docker compose up --build
```

What runs:
- `db` (Postgres 15)
- `api` (FastAPI)
- `ngrok` (public tunnel)
- `twilio-updater` (auto-updates Twilio webhook)

Migrations run automatically on container start.

### 3) Verify keys inside the container (optional)

```bash
docker compose exec api env | grep SHS_OPENAI_API_KEY
docker compose exec api env | grep SHS_DEEPGRAM_API_KEY
docker compose exec api env | grep SHS_TWILIO
```

## Architecture Overview

### System Components

- **API**: FastAPI service handling Twilio webhooks, LLM decisions, scheduling logic.
- **DB**: Postgres stores technicians, service areas, slots, cases, and appointments.
- **ngrok**: Public tunnel for Twilio to reach your local API.
- **twilio-updater**: Updates the Twilio Phone Number webhook to the ngrok URL.
- **External Services**: OpenAI (LLM/TTS) and Deepgram (STT).

### Diagram

```text
Caller Phone
    |
    v
 Twilio  <---(webhook updated by twilio-updater)--- ngrok ---> API (FastAPI)
    |                                                   |      |
    |<-- TTS (OpenAI)                                    |      +--> Postgres (cases, techs, slots)
    +--> STT (Deepgram)                                  |
                                                        +--> LLM decisions (OpenAI)
```

### Voice Flow

High-level flow (voice):

1) Controls (end call, repeat, low-signal)
2) Slot/profile extraction (rules + optional LLM fill)
3) Policy gating (allowed actions + ranking)
4) LLM chooses next action from allowed set
5) Deterministic coercion + execution
6) Booking manager handles slot collection + offers + confirmation
7) Orchestrator performs DB operations and tool calls

Modules:
- `app/services/voice_agent.py`: orchestration, single decision pipeline
- `app/services/voice_policy.py`: allowed actions + ranking + coercion
- `app/services/voice_booking.py`: booking slot collection + phases
- `app/services/voice_controls.py`: repeat/end/low-signal handling
- `app/services/orchestrator.py`: case + availability + booking operations
- `app/api/*`: HTTP + Twilio endpoints

## Configuration

Common env vars:

```bash
SHS_OPENAI_API_KEY=your_openai_api_key
SHS_DEEPGRAM_API_KEY=your_deepgram_api_key
SHS_TWILIO_AUTH_TOKEN=your_twilio_auth_token
SHS_TWILIO_ACCOUNT_SID=your_twilio_account_sid
SHS_TWILIO_PHONE_NUMBER_SID=your_twilio_phone_number_sid
NGROK_AUTHTOKEN=your_ngrok_authtoken
```

Optional:

```bash
SHS_API_KEY=dev-api-key
SHS_ADMIN_API_KEY=dev-admin-key
SHS_REPOSITORY_BACKEND=postgres
SHS_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/shs_agent
SHS_SEED_DEMO_DATA=true
```

## Voice Testing

CLI:

```bash
.venv/bin/python scripts/voice_cli.py
```

Twilio routes (public, no API key):

- `POST /v1/voice/twilio/inbound`
- `POST /v1/voice/twilio/utterance`
- `POST /v1/voice/twilio/status`
- `POST /v1/voice/twilio/stream/inbound`
- `WS /v1/voice/twilio/media-stream?call_id=<CallSid>`

### Phone Call Testing (Twilio)

When using Docker Compose:
1) Set the Twilio + ngrok env vars in `.env`.
2) Run `docker compose up --build`.
3) `twilio-updater` updates your Twilio Phone Number `voice_url` to:
   `https://<ngrok-url>/v1/voice/twilio/inbound`.
4) Call your Twilio number to test.

## Demo Data (Service Areas + Slots)

When `SHS_SEED_DEMO_DATA=true` (default in `docker-compose.yml`), the seed script:
- creates technicians and specialties
- creates service areas for these ZIPs
- generates 3 slots per day for the next 14 days

Serviceable ZIPs (base + nearby):

- 75001, 75006, 75007
- 10010, 10011, 10012
- 60611, 60610, 60614
- 30301, 30303, 30305
- 94107, 94103, 94110
- 78701, 78702, 78703
- 33101, 33102, 33109
- 90210, 90211, 90212

## Auth

Non-public routes require `X-API-Key` (default `dev-api-key`).
Admin routes require `X-Admin-API-Key` (default `dev-admin-key`).

## Docker Notes

- The `api` and `twilio-updater` services read environment variables from `.env` (via `env_file`).
- If you update `.env`, restart the stack: `docker compose down && docker compose up --build`.
