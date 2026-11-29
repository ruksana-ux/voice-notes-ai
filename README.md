<div align="center">
<div align="center">

# 🎙️ Vocalis: AI Voice Assistant & Action-Item Extractor

**A full-stack, AI-powered voice assistant featuring sub-second Deepgram Nova-3 transcription, automatic LLM action-item and summary extraction, and semantic vector search via ChromaDB.**

[![CI](https://github.com/ruksana-ux/voice-notes-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/ruksana-ux/voice-notes-ai/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=for-the-badge&logo=fastapi)](https://fastapi.tiangolo.com)
[![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](https://streamlit.io)
[![Deepgram](https://img.shields.io/badge/Deepgram-Nova--3-13EF93?style=for-the-badge&logo=deepgram&logoColor=black)](https://deepgram.com)
[![ChromaDB](https://img.shields.io/badge/ChromaDB-Vector_Store-orange?style=for-the-badge)](https://trychroma.com)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg?style=for-the-badge)](LICENSE)
[![DOI](https://zenodo.org/badge/1465694084.svg)](https://doi.org/10.5281/zenodo.24442640)

[**🌐 Live Demo**](https://voice-notes-ai-yybdqgn5dyzdnjinqlmxhs.streamlit.app/) • [**📖 Architecture**](#-system-architecture) • [**⚡ Features**](#-key-features) • [**🚀 Quickstart**](#-quickstart)

</div>

---

## 📽️ Demo Preview

```text
 ┌─────────────────────────────────────────────────────────────────────────────────┐
 │  🎙️ Speak or Upload Audio  ──►  ⚡ Deepgram Nova-3 (sub-second speech-to-text)   │
 │                                                  │                              │
 │                                                  ▼                              │
 │  🧠 ChromaDB Vector Embeddings  ◄──  📋 AI Action-Item & Summary Extractor      │
 │  🔍 Semantic Search by Meaning       (Checkable To-Dos, Deadlines & Tasks)      │
 └─────────────────────────────────────────────────────────────────────────────────┘
```

![Vocalis AI Demo](demo.png.png)

---

## ⚡ Key Features

- 👥 **Speaker Diarization & Timestamp Traceability**: Identifies multiple speakers (`Speaker 1`, `Speaker 2`) with sub-second precision; every extracted decision, commitment, and transcript utterance links to clickable audio timestamps (`▶ 00:12 • Speaker 1`) that seek directly into the audio player.
- 🧠 **Cross-Meeting Conversational RAG Memory**: Ask natural-language questions across your entire library of recorded meetings with grounded AI answers and inline timestamp citations (e.g., `[Meeting Title @ 00:42 • Speaker 1]`).
- 📋 **Decision & Commitment Tracking**: Accurately distinguishes strategic decisions from assigned action items with owner tagging, deadline normalization (e.g. "by Friday", "tomorrow"), and automatic fulfillment detection in subsequent meetings.
- 🚨 **Cross-Meeting Contradiction & Blocker Intelligence**: Detects decision reversals, conflicting commitments (e.g. budget, tech stack, or timeline shifts), and recurring unresolved blockers across meetings with two-point side-by-side audio provenance verification.
- 📦 **100MB Audio Limit & Zero-Orphan Storage**: Accommodates 30–60+ minute meetings with a 180s processing timeout; discarding audio or deleting a note cleanly purges SQLite records, commitments, intelligence alerts, ChromaDB vectors, and physical audio files without leaving orphan files.
- 🗑️ **Two-Tier Delete & Discard Safety**: Discard bad recordings before saving, or delete indexed notes from SQLite, ChromaDB, and physical disk with one click.
- 📥 **Formatted Exports**: Export notes, summaries, and action checklists into structured `.txt` files anytime.

---

## 🏛️ System Architecture

```mermaid
flowchart TD
    subgraph Client ["Frontend (Streamlit Studio)"]
        UI["Modern Glassmorphic UI"]
        Mic["In-Browser Mic & File Upload (Up to 100MB)"]
        CommUI["Commitments & Decisions Tracker"]
        IntelUI["Cross-Meeting Intelligence & Contradiction Dashboard"]
        RAGUI["Conversational RAG Memory & Semantic Search"]
    end

    subgraph API ["Backend (FastAPI v3.0)"]
        Router["FastAPI REST Router"]
        AudioVal["MIME & 100MB Payload Validator"]
        STT["Deepgram Nova-3 Diarization Engine"]
        AIEngine["AI Decision & Commitment Extractor"]
        IntelEngine["Cross-Meeting Contradiction & Blocker Engine"]
        RAGEngine["Cross-Meeting Memory Synthesizer"]
    end

    subgraph Storage ["Persistent & Zero-Orphan Storage"]
        SQLite[("SQLite Database\n(notes, commitments, intelligence_alerts)")]
        Chroma[("ChromaDB Vector Store\n(Utterance Chunks & Full Notes)")]
        AudioDisk[("Audio Disk Store\n(data/audio/<uuid>.<ext>)")]
    end

    Mic -->|"1. Audio Bytes (WAV/MP3/M4A)"| AudioVal
    AudioVal -->|"2. Transcribe & Diarize"| STT
    STT -->|"3. Timestamped Utterances"| AIEngine
    AIEngine -->|"4. Decisions & Commitments"| Router
    Router -->|"5. Save Note & Physical Audio"| SQLite & AudioDisk
    Router -->|"6. Utterance Vector Indexing"| Chroma
    Router -->|"7. Compare Prior Meetings"| IntelEngine
    IntelEngine -->|"8. Contradictions & Blockers"| SQLite
    RAGUI -->|"9. Utterance Query"| Chroma
    Chroma -->|"10. Retrieved Chunks"| RAGEngine
    RAGEngine -->|"11. Grounded Answer with Citations"| RAGUI
    SQLite -->|"12. Provenance & Alerts"| IntelUI & CommUI
```

---

## 🛠️ Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend** | Streamlit, Streamlit Mic Recorder | Responsive glassmorphic dashboard & mic recorder |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2 | High-performance asynchronous REST endpoints |
| **Speech-to-Text** | Deepgram Nova-3 API | Industry-leading speech-to-text accuracy and speed |
| **Action Extraction** | Google Gemini / Groq / NLP Rules | Extracts bulleted summaries and to-do action items |
| **Vector Database** | ChromaDB, Sentence-Transformers | Dense vector indexing (`all-MiniLM-L6-v2`) |
| **Database** | SQLite3 (Persistent WAL Mode) | Relational note metadata and checklist storage |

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
# Required
DEEPGRAM_API_KEY=your_deepgram_api_key_here
DEEPGRAM_MODEL=nova-3

# Optional: Add an LLM key for enhanced action-item extraction (Gemini / Groq / OpenAI)
# GEMINI_API_KEY=your_gemini_key_here
# GROQ_API_KEY=your_groq_key_here

# Backend settings
BACKEND_HOST=127.0.0.1
BACKEND_PORT=8000
BACKEND_API_URL=http://127.0.0.1:8000
```

### 5. Launch the Studio
Run the unified command (auto-starts the backend and frontend together):
```bash
python -m streamlit run frontend/app.py
```
Open **[http://localhost:8501](http://localhost:8501)** in your browser!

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
   # Optional
   # GEMINI_API_KEY = "your_gemini_api_key"
   ```
5. Click **Deploy!** 🚀

---

## 📄 License

Distributed under the Apache-2.0 License. See `LICENSE` for more information.
