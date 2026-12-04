<div align="center">
<div align="center">

# 🎙️ Vocalis: AI Voice Assistant & Action-Item Extractor

**A multi-tenant B2B SaaS voice-notes platform: signed direct-to-Cloudinary audio uploads, non-blocking ARQ background workers on Upstash Redis, sub-second Deepgram Nova-3 transcription, LLM action-item extraction, and cross-meeting semantic memory on Supabase pgvector.**

[![CI](https://github.com/ruksana-ux/voice-notes-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/ruksana-ux/voice-notes-ai/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=for-the-badge&logo=fastapi)](https://fastapi.tiangolo.com)
[![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](https://streamlit.io)
[![Deepgram](https://img.shields.io/badge/Deepgram-Nova--3-13EF93?style=for-the-badge&logo=deepgram&logoColor=black)](https://deepgram.com)
[![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL_+_pgvector-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com)
[![Cloudinary](https://img.shields.io/badge/Cloudinary-Signed_Audio-3448C5?style=for-the-badge&logo=cloudinary&logoColor=white)](https://cloudinary.com)
[![Upstash](https://img.shields.io/badge/Upstash-Redis_+_ARQ-00E9A3?style=for-the-badge&logo=redis&logoColor=black)](https://upstash.com)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg?style=for-the-badge)](LICENSE)
[![DOI](https://zenodo.org/badge/1465694084.svg)](https://doi.org/10.5281/zenodo.24442640)

[**🌐 Live Demo**](https://voice-notes-ai-yybdqgn5dyzdnjinqlmxhs.streamlit.app/) • [**📖 Architecture**](#-system-architecture) • [**⚡ Features**](#-key-features) • [**🚀 Quickstart**](#-quickstart)

</div>

---

## 📽️ Demo Preview

```text
 ┌────────────────────────────────────────────────────────────────────────────────────┐
 │  🎙️ Speak or Upload Audio ──► 🔐 Signed Cloudinary Upload (direct-to-cloud)        │
 │                                          │                                         │
 │                                          ▼                                         │
 │  📥 POST /api/audio/process ──► 202 Accepted ──► Upstash Redis (ARQ queue)          │
 │                                          │                                         │
 │                                          ▼                                         │
 │  ⚡ ARQ Worker: Deepgram Nova-3 ──► 🧠 LLM extraction ──► 🚨 Contradiction engine    │
 │                                          │                                         │
 │                                          ▼                                         │
 │  🗄️ Supabase PostgreSQL + pgvector  ◄──  status: ready / failed                     │
 └────────────────────────────────────────────────────────────────────────────────────┘
```

---

## ⚡ Key Features

- 👥 **Speaker Diarization & Timestamp Traceability**: Identifies multiple speakers (`Speaker 1`, `Speaker 2`) with sub-second precision; every extracted decision, commitment, and transcript utterance links to clickable audio timestamps (`▶ 00:12 • Speaker 1`) that seek directly into the audio player.
- 🧠 **Cross-Meeting Conversational RAG Memory**: Ask natural-language questions across your entire library of recorded meetings with grounded AI answers and inline timestamp citations (e.g., `[Meeting Title @ 00:42 • Speaker 1]`).
- 📋 **Decision & Commitment Tracking**: Accurately distinguishes strategic decisions from assigned action items with owner tagging, deadline normalization (e.g. "by Friday", "tomorrow"), and automatic fulfillment detection in subsequent meetings.
- 🚨 **Cross-Meeting Contradiction & Blocker Intelligence**: Detects decision reversals, conflicting commitments (e.g. budget, tech stack, or timeline shifts), and recurring unresolved blockers across meetings with two-point side-by-side audio provenance verification.
- ☁️ **Signed Direct-to-Cloudinary Uploads**: The browser uploads audio straight to Cloudinary with short-lived signed parameters, so 100MB files never transit FastAPI. `public_id` values are tenant-scoped as `vocalis/<org_id>/<note_id>`.
- ⚡ **Non-Blocking ARQ Background Workers**: `POST /api/audio/process` returns **`202 Accepted`** in milliseconds while an ARQ worker on Upstash Redis runs Deepgram diarization, LLM extraction, pgvector indexing, and contradiction detection. Clients poll `GET /api/notes/{id}/status`.
- 🧱 **Resilient Status Lifecycle**: Notes move through `uploading → processing → ready` (or `failed` with a stored `error_message`). If Redis is temporarily unavailable, processing falls back inline so no note is lost.
- 📦 **100MB Audio Limit & Zero-Orphan Storage**: Accommodates 30–60+ minute meetings; deleting a note purges the Supabase row, commitments, intelligence alerts, pgvector embeddings, and the Cloudinary audio object via `uploader.destroy(..., resource_type="video")`.
- 🗑️ **Two-Tier Delete & Discard Safety**: Discard bad recordings before saving, or delete indexed notes from Supabase, pgvector, and Cloudinary with one click.
- 🔐 **Multi-Tenant B2B Isolation**: Every query, vector search, signed upload, and background job is scoped to the Clerk `org_id`; cross-org reads and deletes return `404`.
- 🔔 **Slack & Custom Webhooks**: Admins can configure a Slack incoming-webhook URL and/or a custom HTTPS endpoint in **Org Settings**. When a meeting reaches `ready`, the worker POSTs a formatted JSON summary, commitments, and contradiction alerts with a 10s timeout; delivery failures are logged and never fail the meeting job.
- 📅 **Calendar & Meeting-Bot Audio Ingestion**: `POST /api/meetings/ingest-url` accepts an authenticated `{ meeting_url, title?, calendar_event_id? }`, validates the `http(s)` URL, creates an org-scoped pending note, and enqueues the same ARQ pipeline (with inline fallback) for calendar recordings and meeting-bot audio.
- 📥 **Formatted Exports**: Export notes, summaries, and action checklists into structured `.txt` files anytime.

---

## 🏛️ System Architecture

```mermaid
flowchart TD
    subgraph Client ["Frontend (Streamlit)"]
        UI["Glassmorphic Dashboard"]
        Mic["Mic / File Upload (up to 100MB)"]
        Poller["Status Poller\nGET /api/notes/{id}/status"]
        CommUI["Commitments & Decisions Tracker"]
        IntelUI["Cross-Meeting Intelligence Dashboard"]
        RAGUI["Conversational RAG Memory"]
    end

    subgraph Edge ["FastAPI API (non-blocking)"]
        Router["REST Router + Clerk JWT tenant resolution"]
        Signed["POST /api/audio/signed-upload\n→ Cloudinary signature + pending note"]
        Enqueue["POST /api/audio/process\n→ 202 Accepted"]
        Status["GET /api/notes/{id}/status\nGET /api/notes/{id}"]
        RAGEngine["Cross-Meeting Memory Synthesizer"]
        SyncFallback["SYNC_PROCESSING=true\ninline fallback"]
    end

    subgraph Cloud ["Managed Cloud Services"]
        Cloudinary[("Cloudinary Audio\nvocalis/{org_id}/{note_id}")]
        Redis[("Upstash Redis\nARQ job queue (TLS)")]
        Worker["ARQ Worker\nbackend.worker.WorkerSettings"]
        STT["Deepgram Nova-3\nDiarization + Utterances"]
        AIEngine["LLM / NLP\nDecisions & Commitments"]
        IntelEngine["Contradiction & Blocker Engine"]
    end

    subgraph Data ["Supabase PostgreSQL + pgvector"]
        Notes[("notes\nstatus, error_message, audio_public_id")]
        Commitments[("commitments")]
        Alerts[("intelligence_alerts")]
        Vectors[("note_embeddings\npgvector utterance chunks")]
    end

    Mic -->|"1. request signed params"| Signed
    Signed -->|"2. signature + note_id"| Mic
    Mic -->|"3. direct HTTPS upload"| Cloudinary
    Mic -->|"4. note_id + public_id"| Enqueue
    Enqueue -->|"5. enqueue job"| Redis
    Enqueue -->|"202 immediately"| Poller
    Redis -->|"6. dequeue"| Worker
    Worker -->|"7. fetch audio URL"| Cloudinary
    Worker -->|"8. transcribe"| STT
    STT -->|"9. timestamped utterances"| AIEngine
    AIEngine -->|"10. decisions & commitments"| Worker
    Worker -->|"11. compare history"| IntelEngine
    IntelEngine -->|"12. alerts"| Alerts
    Worker -->|"13. save note + embeddings"| Notes & Commitments & Vectors
    Worker -->|"14. status ready / failed"| Notes
    Poller -->|"15. poll progress"| Status
    Status --> Notes
    SyncFallback -.-> Worker
    RAGUI -->|"query"| RAGEngine
    RAGEngine -->|"vector search (org-scoped)"| Vectors
    Notes --> CommUI & IntelUI
```

---

## 🛠️ Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend** | Streamlit, Streamlit Mic Recorder | Responsive glassmorphic dashboard, mic recorder, and async status polling |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2 | Non-blocking REST endpoints, `202 Accepted` enqueue, tenant-scoped routes |
| **Auth & Tenancy** | Clerk JWT / JWKS (`PyJWT` + `cryptography`) | Extracts `org_id` / `user_id`; all reads, writes, vectors, and jobs are org-scoped |
| **Audio Storage** | Cloudinary (signed direct uploads, `resource_type="video"`) | Direct-to-cloud 100MB audio uploads, HTTPS playback, Deepgram URL ingestion, zero-orphan deletion |
| **Background Queue** | Upstash Redis + ARQ (TLS `rediss://`) | Durable async job queue with retries, timeouts, and status lifecycle |
| **Speech-to-Text** | Deepgram Nova-3 API | Diarized, timestamped transcription |
| **Action Extraction** | Google Gemini / Groq / OpenAI / NLP Rules | Summaries, decisions, commitments, deadlines, fulfillment detection |
| **Vector Database** | Supabase PostgreSQL + pgvector, Sentence-Transformers | Tenant-scoped utterance and note embeddings (`all-MiniLM-L6-v2`) |
| **Database** | Supabase PostgreSQL 17 | Notes, commitments, intelligence alerts, embeddings, RLS policies |
| **Testing / CI** | pytest, GitHub Actions | Offline in-memory fallback + mocked Cloudinary/ARQ; live-service smoke checks |

---

## 🚀 Quickstart

### 1. Clone the repository
```bash
git clone https://github.com/ruksana-ux/voice-notes-ai.git
cd voice-notes-ai
```

### 2. Set up a virtual environment
```bash
# Windows
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Create a `.env` file in the root directory:
```env
# Speech-to-text (required)
DEEPGRAM_API_KEY=your_deepgram_api_key_here
DEEPGRAM_MODEL=nova-3

# Supabase PostgreSQL + pgvector (required for multi-tenant persistence)
DATABASE_URL=postgresql://postgres.<project>:<password>@<host>:5432/postgres

# Clerk B2B auth (required in production; DEV_BYPASS_AUTH=true for local dev)
CLERK_JWKS_URL=https://<your-clerk-domain>/.well-known/jwks.json
DEV_BYPASS_AUTH=true
DEV_DEFAULT_ORG_ID=org_dev_default
DEV_DEFAULT_USER_ID=user_dev_default

# Cloudinary signed audio storage (required for cloud uploads)
CLOUDINARY_CLOUD_NAME=your_cloud_name
CLOUDINARY_API_KEY=your_api_key
CLOUDINARY_API_SECRET=your_api_secret

# Upstash Redis + ARQ worker queue (required for async processing)
UPSTASH_REDIS_URL=rediss://default:<password>@<host>:6379

# Set to true only for local debugging without a worker (blocks the request)
SYNC_PROCESSING=false

# Optional: Add an LLM key for enhanced action-item extraction (Gemini / Groq / OpenAI)
# GEMINI_API_KEY=your_gemini_key_here
# GROQ_API_KEY=your_groq_key_here

# Backend settings
BACKEND_HOST=127.0.0.1
BACKEND_PORT=8000
BACKEND_API_URL=http://127.0.0.1:8000
```

> The API applies `backend/schema.sql` idempotently at startup, adding `status`, `error_message`, `audio_public_id`, the `idx_notes_org_status` index, and all RLS policies.

### 5. Launch the API, worker, and Studio
Run the three processes in separate terminals:

```bash
# Terminal 1 — FastAPI (signed uploads + 202 enqueue + status polling)
uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — ARQ worker (Deepgram + AI + pgvector + contradictions)
arq backend.worker.WorkerSettings

# Terminal 3 — Streamlit client
python -m streamlit run frontend/app.py
```

Open **[http://localhost:8501](http://localhost:8501)** in your browser!

If `UPSTASH_REDIS_URL` is unset, `POST /api/audio/process` automatically falls back to inline processing (and logs the failure), so the app remains usable for local demos.

---

## ☁️ Deployment on Streamlit Community Cloud

1. Fork or push this repository to GitHub.
2. Sign in to **[share.streamlit.io](https://share.streamlit.io)**.
3. Click **New app** and select:
   - **Repository**: `ruksana-ux/voice-notes-ai`
   - **Branch**: `main`
   - **Main file path**: `frontend/app.py`
4. In **Advanced Settings** &rarr; **Secrets**, paste:
   ```toml
   DEEPGRAM_API_KEY = "your_deepgram_api_key"
   DEEPGRAM_MODEL = "nova-3"
   DATABASE_URL = "postgresql://..."
   CLERK_JWKS_URL = "https://<your-clerk-domain>/.well-known/jwks.json"
   DEV_BYPASS_AUTH = "false"
   CLOUDINARY_CLOUD_NAME = "your_cloud_name"
   CLOUDINARY_API_KEY = "your_api_key"
   CLOUDINARY_API_SECRET = "your_api_secret"
   UPSTASH_REDIS_URL = "rediss://default:<password>@<host>:6379"
   BACKEND_API_URL = "https://<your-fastapi-service>"
   SYNC_PROCESSING = "false"
   # Optional LLM provider
   # GEMINI_API_KEY = "your_gemini_api_key"
   ```
5. Deploy the FastAPI service and the ARQ worker to any always-on container host (Render, Railway, Fly.io, or Docker), using the same environment variables. The Streamlit app talks to `BACKEND_API_URL`.
6. Click **Deploy!** 🚀

> **Worker command:** `arq backend.worker.WorkerSettings`

---

## 📄 License

Distributed under the Apache-2.0 License. See `LICENSE` for more information.
