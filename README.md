<div align="center">
<div align="center">

# 🎙️ Vocalis: AI Voice Assistant & Action-Item Extractor

**A multi-tenant B2B SaaS voice-notes platform: signed direct-to-Cloudinary audio uploads, non-blocking ARQ background workers on Upstash Redis, sub-second Deepgram Nova-3 transcription, LLM action-item extraction, and cross-meeting semantic memory on Supabase pgvector.**

[![CI](https://github.com/ruksana-ux/voice-notes-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/ruksana-ux/voice-notes-ai/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=for-the-badge&logo=fastapi)](https://fastapi.tiangolo.com)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)](https://nextjs.org)
[![Clerk](https://img.shields.io/badge/Clerk-B2B_Organizations-6C47FF?style=for-the-badge)](https://clerk.com)
[![Deepgram](https://img.shields.io/badge/Deepgram-Nova--3-13EF93?style=for-the-badge&logo=deepgram&logoColor=black)](https://deepgram.com)
[![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL_+_pgvector-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com)
[![Cloudinary](https://img.shields.io/badge/Cloudinary-Signed_Audio-3448C5?style=for-the-badge&logo=cloudinary&logoColor=white)](https://cloudinary.com)
[![Upstash](https://img.shields.io/badge/Upstash-Redis_+_ARQ-00E9A3?style=for-the-badge&logo=redis&logoColor=black)](https://upstash.com)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg?style=for-the-badge)](LICENSE)
[![DOI](https://zenodo.org/badge/1465694084.svg)](https://doi.org/10.5281/zenodo.24442640)

[**📖 Architecture**](#-system-architecture) • [**⚡ Features**](#-key-features) • [**🚀 Quickstart**](#-quickstart)

</div>

---

## 📽️ Demo Preview

```text
 ┌────────────────────────────────────────────────────────────────────────────────────┐
 │  🔐 Clerk B2B sign-in ──► org_id + org:admin / org:member JWT verification          │
 │                                          │                                         │
 │  🎙️ Next.js /web (React 19) ──► 🔐 Signed direct-to-Cloudinary upload (≤ 100MB)     │
 │                                          │                                         │
 │  📥 POST /api/audio/process ──► 202 Accepted ──► Upstash Redis (ARQ queue)          │
 │                                          │                                         │
 │  ⚡ ARQ Worker: Deepgram Nova-3 ──► 🧠 LLM extraction ──► 🚨 Contradiction engine    │
 │                                          │                                         │
 │  🔔 Slack / custom webhooks ◄── summary ◄┤                                         │
 │  🗄️ Supabase PostgreSQL + pgvector ◄─────┘  status: ready / failed                 │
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
    subgraph Frontend["Frontend — Next.js 16 (web/)"]
        UI["App Router · React 19 · TypeScript\nTailwind CSS 4"]
        Rec["Mic / 100MB Upload\nWaveSurfer.js waveform + timestamp seek"]
        Portal["B2B2C Client Portal\n/share/[token]"]
    end

    subgraph Auth["Auth & RBAC — Clerk B2B"]
        Clerk["Clerk Organizations\nJWT + JWKS verification"]
        RBAC["org_id tenant scoping\norg:admin vs org:member"]
    end

    subgraph Backend["Backend API — FastAPI (backend/)"]
        Router["REST Router"]
        Signed["POST /api/audio/signed-upload"]
        Process["POST /api/audio/process\nPOST /api/meetings/ingest-url\n→ 202 Accepted"]
        Status["GET /api/notes/{id}/status"]
        Shares["Share links\n+ trimmed audio clips"]
        OrgCfg["GET/PUT /api/org/settings\nadmin only"]
    end

    subgraph Async["Async Workers — Upstash Redis + ARQ"]
        Redis[("Upstash Redis\nTLS job queue")]
        Worker["ARQ Worker\nbackend.worker.WorkerSettings"]
        STT["Deepgram Nova-3\nmip_opt_out + diarization"]
        Intelligence["LLM commitments +\ncontradiction / blocker engine"]
        Retention["Retention cron\ncleanup_expired_audio"]
        Webhooks["Slack / custom webhooks\n10s timeout · non-fatal"]
    end

    subgraph Cloudinary["Cloudinary"]
        Audio[("Signed audio assets\nvocalis/{org_id}/{note_id}\nso_&lt;start&gt;,eo_&lt;end&gt; clips")]
    end

    subgraph Data["Supabase PostgreSQL + pgvector (RLS)"]
        Notes[("notes")]
        Commitments[("commitments")]
        Alerts[("intelligence_alerts")]
        Vectors[("note_embeddings\npgvector")]
        Settings[("org_settings")]
        ShareLinks[("share_links")]
    end

    Rec -->|"1. request signature"| Signed
    Signed -->|"2. signed params + pending note"| Rec
    Rec -->|"3. direct HTTPS upload"| Audio
    Rec -->|"4. note_id"| Process
    Process -->|"5. enqueue job"| Redis
    Process -->|"202 immediately"| Status
    Redis -->|"6. dequeue"| Worker
    Worker -->|"7. fetch audio / trimmed clip"| Audio
    Worker -->|"8. transcribe"| STT
    STT -->|"9. utterances"| Intelligence
    Worker -->|"10. persist note, commitments,\nalerts, embeddings"| Notes
    Worker --> Commitments & Alerts & Vectors
    Worker -->|"11. status ready / failed"| Notes
    Worker -->|"12. POST summary"| Webhooks
    Retention -->|"nightly policy check"| Settings
    Retention -->|"delete expired audio"| Audio
    Webhooks -->|"read URLs"| Settings
    Status -->|"poll"| Notes
    UI -->|"sign-in"| Clerk
    Portal -->|"public token"| Shares
    Clerk --> RBAC --> Router
    Router --> Signed & Process & Status & Shares & OrgCfg
    Shares --> ShareLinks
    OrgCfg --> Settings
```

---

## 🛠️ Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend** | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, WaveSurfer.js | B2B command center: mic/100MB upload, waveform playback, timestamp seek, status polling |
| **Client Portal** | Next.js ` /share/[token] ` route | Tokenized, read-only B2B2C meeting share pages with optional transcript hiding |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2 | Non-blocking REST endpoints, `202 Accepted` enqueue, tenant-scoped routes |
| **Auth & RBAC** | Clerk B2B Organizations + JWT/JWKS (`PyJWT` + `cryptography`) | Verifies `org_id` / `user_id` and enforces `org:admin` vs `org:member` |
| **Audio Storage** | Cloudinary signed direct uploads (`resource_type="video"`) + transformations | Direct-to-cloud 100MB uploads, HTTPS playback, `so_<start>,eo_<end>` trimmed clips, zero-orphan deletion |
| **Background Queue** | Upstash Redis + ARQ (TLS `rediss://`) | Durable async job queue with retries, timeouts, and status lifecycle |
| **Speech-to-Text** | Deepgram Nova-3 API with `mip_opt_out` | Diarized, timestamped transcription; zero-data-retention opt-out per org |
| **Intelligence** | Google Gemini / Groq / OpenAI / NLP rules | Summaries, decisions, commitments, deadlines, fulfillment detection, contradiction alerts |
| **Outgoing Integrations** | `httpx` webhooks + `POST /api/meetings/ingest-url` | Slack/custom webhook delivery on `ready`; calendar & meeting-bot audio ingestion |
| **Retention** | ARQ cron `cleanup_expired_audio` | Nightly org retention sweep; skips notes with an active share link |
| **Vector Database** | Supabase PostgreSQL + pgvector, Sentence-Transformers | Tenant-scoped note/utterance embeddings (`all-MiniLM-L6-v2`) |
| **Database** | Supabase PostgreSQL 17 + Row-Level Security | Notes, commitments, alerts, embeddings, `org_settings`, `share_links`, RLS policies |
| **Testing / CI** | pytest, GitHub Actions, `next build` | Offline in-memory fallback + mocked Cloudinary/ARQ; TypeScript/Next.js build verification |

---

## 📁 Project Structure

```text
voice-notes-ai/
├── backend/                    # FastAPI API + ARQ worker + shared services
│   ├── main.py                 # Routes: uploads, notes, share links, org settings, ingest-url
│   ├── auth.py                 # Clerk JWT/JWKS verification + org RBAC
│   ├── worker.py               # ARQ pipeline, webhooks, retention cron
│   ├── database.py             # Supabase/Postgres access, RLS, async helpers
│   ├── schema.sql              # Idempotent schema + RLS (notes, commitments, alerts, org_settings)
│   ├── deepgram_service.py     # Deepgram Nova-3 diarization + mip_opt_out
│   ├── ai_service.py           # LLM extraction + cross-meeting intelligence
│   ├── storage_cloudinary.py   # Signed uploads, playback, trimmed clips, deletion
│   └── vector_store.py         # Supabase pgvector embeddings/search
├── web/                        # Next.js 16 B2B dashboard + B2B2C client portal
│   ├── src/app/                # App Router: /dashboard, /share/[token], /sign-in, /sign-up
│   ├── src/components/         # Dashboard panels, upload dropzone, waveform player
│   └── src/lib/                # API client, shared types, playback, Clerk hooks
├── tests/
│   └── test_api.py             # pytest: API, worker, webhooks, ingestion, org isolation
├── requirements.txt
└── README.md
```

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

Copy the provided examples, then fill in real values:

```bash
cp .env.example .env                  # FastAPI + ARQ worker
cp web/.env.example web/.env.local    # Next.js
```

**Root `.env` (backend + worker):**
```env
# Speech-to-text (required)
DEEPGRAM_API_KEY=your_deepgram_api_key_here
DEEPGRAM_MODEL=nova-3

# Supabase PostgreSQL + pgvector (required)
DATABASE_URL=postgresql://postgres.<project>:<password>@<host>:5432/postgres

# Clerk B2B auth (set DEV_BYPASS_AUTH=false in production)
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

# Optional LLM provider for richer extraction (Gemini / Groq / OpenAI)
# GEMINI_API_KEY=your_gemini_key_here
# GROQ_API_KEY=your_groq_key_here

# Set true only for local debugging without a worker (blocks the request)
SYNC_PROCESSING=false
```

**`web/.env.local` (Next.js):**
```env
NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=pk_test_your_publishable_key
CLERK_SECRET_KEY=sk_test_your_secret_key
NEXT_PUBLIC_CLERK_SIGN_IN_URL=/sign-in
NEXT_PUBLIC_CLERK_SIGN_UP_URL=/sign-up
NEXT_PUBLIC_BACKEND_API_URL=http://127.0.0.1:8000
```

> At startup the API applies `backend/schema.sql` idempotently, creating/upgrading `notes`, `commitments`, `intelligence_alerts`, `share_links`, `org_settings` (retention + Slack/custom webhooks), the pgvector tables, and all RLS policies.

### 5. Launch the API, worker, and Next.js app
Install web dependencies once, then run all three processes in separate terminals:

```bash
# Terminal 1 — FastAPI: signed uploads, 202 enqueue, status polling, shares & settings
uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — ARQ worker: Deepgram + AI + pgvector + contradictions + webhooks + retention
arq backend.worker.WorkerSettings

# Terminal 3 — Next.js 16 dashboard + B2B2C client portal
cd web
npm install
npm run dev
```

Open **[http://localhost:3000](http://localhost:3000)** for the B2B command center. Clerk protects `/dashboard`; `/share/[token]` is a public, tokenized client portal. Set `DEV_BYPASS_AUTH=false` with real Clerk keys to exercise `org:admin` vs `org:member` RBAC locally.

If `UPSTASH_REDIS_URL` is unreachable, `POST /api/audio/process` and `POST /api/meetings/ingest-url` automatically fall back to inline processing (and log the failure), so the app remains usable for local demos.

---

## ☁️ Deployment

The Phase 3 stack runs as three deployables backed by managed services:

| Component | Recommended host | Notes |
| :--- | :--- | :--- |
| `web/` (Next.js 16) | Vercel | Set `NEXT_PUBLIC_*` + `CLERK_SECRET_KEY`; point `NEXT_PUBLIC_BACKEND_API_URL` at the API |
| `backend/` API | Render / Railway / Fly.io / Docker | Run `uvicorn backend.main:app --host 0.0.0.0 --port $PORT` |
| ARQ worker | Same host family as the API | Run `arq backend.worker.WorkerSettings` as a separate worker process |
| Postgres + pgvector | Supabase | Apply `backend/schema.sql` on boot; RLS enforces `org_id` isolation |
| Redis queue | Upstash | Use the `rediss://` TLS URL |
| Audio | Cloudinary | Signed direct uploads + transformation-based trimmed clips |

1. Push the repository to GitHub.
2. Create the Supabase project, enable `pgvector`, and set `DATABASE_URL`.
3. Create the Upstash Redis database and set `UPSTASH_REDIS_URL`.
4. Configure Cloudinary and Clerk B2B Organizations, then set the backend and `web/` env vars from the examples above.
5. Deploy `web/` to Vercel and the API + worker to your container host.
6. Set `DEV_BYPASS_AUTH=false` and `SYNC_PROCESSING=false` in production.

> **Worker command:** `arq backend.worker.WorkerSettings`

---

## 📄 License

Distributed under the Apache-2.0 License. See `LICENSE` for more information.
