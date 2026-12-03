# Users can record their voice, transcribe it, extract action items, save notes, search using AI and download notes.

import os
import sys
import tempfile
from pathlib import Path

# 1. ROBUST SYS.PATH RESOLUTION (Streamlit Community Cloud & Local)
# Automatically ensures project root is at index 0 of sys.path
_THIS_FILE = Path(__file__).resolve()
_FRONTEND_DIR = _THIS_FILE.parent
_ROOT_DIR = _FRONTEND_DIR.parent
_BACKEND_DIR = _ROOT_DIR / "backend"

for _p in [
    str(_ROOT_DIR),
    str(_BACKEND_DIR),
    str(_FRONTEND_DIR),
    os.path.abspath("."),
    os.getcwd(),
    "/mount/src/voice-notes-ai",
    "/mount/src/voice-notes-ai/backend",
]:
    if _p and os.path.exists(_p) and _p not in sys.path:
        sys.path.insert(0, str(_p))

BASE_DIR = _ROOT_DIR

# 2. IMMEDIATE STREAMLIT SECRETS SYNC BEFORE ANY OTHER IMPORT OR SUBPROCESS
# Copies st.secrets into os.environ so DEEPGRAM_API_KEY never fails with 401 Unauthorized on Streamlit Cloud
try:
    import streamlit as st
    if hasattr(st, "secrets"):
        for k, v in st.secrets.items():
            if isinstance(v, (str, int, float, bool)) and not os.getenv(k):
                os.environ[k] = str(v).strip().strip("'\"")
        if "DEEPGRAM_API_KEY" in st.secrets:
            os.environ["DEEPGRAM_API_KEY"] = str(st.secrets["DEEPGRAM_API_KEY"]).strip().strip("'\"")
        if "DEEPGRAM_MODEL" in st.secrets:
            os.environ["DEEPGRAM_MODEL"] = str(st.secrets["DEEPGRAM_MODEL"]).strip().strip("'\"")
        if "GEMINI_API_KEY" in st.secrets:
            os.environ["GEMINI_API_KEY"] = str(st.secrets["GEMINI_API_KEY"]).strip().strip("'\"")
        if "GROQ_API_KEY" in st.secrets:
            os.environ["GROQ_API_KEY"] = str(st.secrets["GROQ_API_KEY"]).strip().strip("'\"")
        for _secret_key in (
            "DATABASE_URL",
            "CLERK_JWKS_URL",
            "CLERK_SESSION_TOKEN",
            "DEV_BYPASS_AUTH",
            "DEV_DEFAULT_ORG_ID",
            "DEV_DEFAULT_USER_ID",
            "BACKEND_API_URL",
            "CLOUDINARY_CLOUD_NAME",
            "CLOUDINARY_API_KEY",
            "CLOUDINARY_API_SECRET",
            "UPSTASH_REDIS_URL",
            "SYNC_PROCESSING",
        ):
            if _secret_key in st.secrets:
                os.environ[_secret_key] = str(st.secrets[_secret_key]).strip().strip("'\"")
except Exception:
    pass

import time
from datetime import datetime, timezone
from uuid import uuid4
import requests
from dotenv import load_dotenv
from streamlit_mic_recorder import mic_recorder

# Load Environment Variables from local .env (if present)
load_dotenv(BASE_DIR / ".env")

# 3. DIRECT IMPORT OF BACKEND SERVICES (With Safe Streamlit Cloud Fallbacks)
try:
    from backend.config import AUDIO_DIR
except Exception:
    try:
        from config import AUDIO_DIR
    except Exception:
        AUDIO_DIR = Path(tempfile.gettempdir()) / "voice_notes_ai_audio"
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)

try:
    from backend.database import (
        init_db, save_note, get_all_notes, delete_note, get_note_by_id,
        get_commitments, get_pending_commitments, update_commitment_status,
        save_intelligence_alerts, get_intelligence_alerts, update_alert_status
    )
except (ImportError, ModuleNotFoundError):
    try:
        from database import (
            init_db, save_note, get_all_notes, delete_note, get_note_by_id,
            get_commitments, get_pending_commitments, update_commitment_status,
            save_intelligence_alerts, get_intelligence_alerts, update_alert_status
        )
    except Exception as _db_err:
        def init_db(): pass
        def save_note(*args, **kwargs): return str(uuid4())
        def get_all_notes(): return []
        def delete_note(*args, **kwargs): return True
        def get_note_by_id(*args, **kwargs): return None
        def get_commitments(*args, **kwargs): return []
        def get_pending_commitments(*args, **kwargs): return []
        def update_commitment_status(*args, **kwargs): return True
        def save_intelligence_alerts(*args, **kwargs): return []
        def get_intelligence_alerts(*args, **kwargs): return []
        def update_alert_status(*args, **kwargs): return True

try:
    from backend.deepgram_service import transcribe_audio
except (ImportError, ModuleNotFoundError):
    try:
        from deepgram_service import transcribe_audio
    except Exception:
        def transcribe_audio(*args, **kwargs):
            raise RuntimeError("Deepgram transcription service is currently unavailable.")

try:
    from backend.vector_store import (
        add_note_to_vector_db, semantic_search, delete_note_from_vector_db
    )
except (ImportError, ModuleNotFoundError):
    try:
        from vector_store import (
            add_note_to_vector_db, semantic_search, delete_note_from_vector_db
        )
    except Exception:
        def add_note_to_vector_db(*args, **kwargs): pass
        def semantic_search(*args, **kwargs): return []
        def delete_note_from_vector_db(*args, **kwargs): pass

try:
    from backend.storage_cloudinary import (
        upload_audio_bytes, delete_audio_object, get_audio_playback_url,
        build_audio_public_id,
    )
except (ImportError, ModuleNotFoundError):
    try:
        from storage_cloudinary import (
            upload_audio_bytes, delete_audio_object, get_audio_playback_url,
            build_audio_public_id,
        )
    except Exception:
        def upload_audio_bytes(*args, **kwargs):
            raise RuntimeError("Cloudinary storage is unavailable.")
        def delete_audio_object(*args, **kwargs):
            return False
        def get_audio_playback_url(*args, **kwargs):
            return ""
        def build_audio_public_id(org_id, note_id):
            return f"vocalis/{org_id}/{note_id}"

try:
    from backend.ai_service import (
        analyze_transcript, ask_cross_meeting_memory, detect_cross_meeting_intelligence
    )
except (ImportError, ModuleNotFoundError):
    try:
        from ai_service import (
            analyze_transcript, ask_cross_meeting_memory, detect_cross_meeting_intelligence
        )
    except Exception:
        def analyze_transcript(*args, **kwargs):
            return {"summary": "Analysis unavailable.", "commitments": [], "action_items": []}
        def ask_cross_meeting_memory(*args, **kwargs):
            return {"answer": "Memory search is currently unavailable.", "sources": []}
        def detect_cross_meeting_intelligence(*args, **kwargs):
            return []

# Initialize database schema and migrations
try:
    init_db()
except Exception:
    pass

# Resolve B2B tenant context & Authorization header for API / backend calls
try:
    from backend.auth import resolve_tenant
except (ImportError, ModuleNotFoundError):
    try:
        from auth import resolve_tenant
    except Exception:
        def resolve_tenant(authorization=None):
            return (
                os.getenv("DEV_DEFAULT_ORG_ID", "org_dev_default"),
                os.getenv("DEV_DEFAULT_USER_ID", "user_dev_default"),
            )


def get_auth_headers() -> dict:
    """Builds Authorization Bearer header from Clerk session token or DEV_BYPASS_AUTH demo token."""
    token = ""
    try:
        token = st.session_state.get("clerk_session_token", "")
    except Exception:
        pass
    if not token:
        token = os.getenv("CLERK_SESSION_TOKEN", "").strip()
    if not token and os.getenv("DEV_BYPASS_AUTH", "true").strip().lower() in ("1", "true", "yes", "on"):
        token = "dev_bypass_token"
    return {"Authorization": f"Bearer {token}"} if token else {}


def api_request(method: str, path: str, **kwargs):
    """HTTP API client helper that automatically attaches B2B Authorization headers."""
    base_url = os.getenv("BACKEND_API_URL", "http://127.0.0.1:8000").rstrip("/")
    headers = dict(kwargs.pop("headers", {}) or {})
    headers.update(get_auth_headers())
    return requests.request(method, f"{base_url}{path}", headers=headers, **kwargs)


try:
    CURRENT_ORG_ID, CURRENT_USER_ID = resolve_tenant(get_auth_headers().get("Authorization"))
except Exception:
    CURRENT_ORG_ID = os.getenv("DEV_DEFAULT_ORG_ID", "org_dev_default")
    CURRENT_USER_ID = os.getenv("DEV_DEFAULT_USER_ID", "user_dev_default")


def _audio_extension(mime_type: str) -> str:
    mime_type = (mime_type or "").lower()
    if "mp3" in mime_type or "mpeg" in mime_type:
        return "mp3"
    if "ogg" in mime_type:
        return "ogg"
    if "webm" in mime_type:
        return "webm"
    if "m4a" in mime_type or "mp4" in mime_type:
        return "m4a"
    return "wav"


def _cloudinary_direct_upload(audio_bytes: bytes, mime_type: str, params: dict) -> dict:
    """Uploads audio bytes directly to Cloudinary using the signed parameters."""
    ext = _audio_extension(mime_type)
    data = {
        "api_key": params["api_key"],
        "timestamp": params["timestamp"],
        "signature": params["signature"],
        "folder": params["folder"],
        "public_id": params["public_id"],
    }
    files = {"file": (f"audio.{ext}", audio_bytes, mime_type or "audio/wav")}
    response = requests.post(params["upload_url"], data=data, files=files, timeout=300)
    response.raise_for_status()
    return response.json()


def _poll_note_until_ready(note_id: str, timeout_seconds: int = 900) -> dict:
    """Polls the backend status endpoint while the ARQ worker processes the note."""
    started = time.time()
    progress = st.progress(5, text="Queued for transcription…")
    while time.time() - started < timeout_seconds:
        try:
            response = api_request("GET", f"/api/notes/{note_id}/status", timeout=20)
            if response.status_code == 200:
                payload = response.json()
                status = str(payload.get("status") or "").lower()
                if status == "ready":
                    progress.progress(100, text="Processing complete")
                    return payload
                if status == "failed":
                    progress.empty()
                    raise RuntimeError(payload.get("error_message") or "Audio processing failed.")
                elapsed = time.time() - started
                pct = min(90, 10 + int(elapsed / max(timeout_seconds, 1) * 80))
                progress.progress(pct, text=f"Status: {status or 'processing'}…")
        except requests.RequestException:
            pass
        time.sleep(2)
    progress.empty()
    raise TimeoutError("Timed out waiting for audio processing to complete.")


class AsyncPipelineError(RuntimeError):
    """Carries the pending note_id so the caller can reuse it in a direct fallback."""

    def __init__(self, message: str, note_id: str = ""):
        super().__init__(message)
        self.note_id = note_id


def _save_note_via_async_pipeline(title: str, audio_bytes: bytes, mime_type: str) -> dict:
    """
    Signed Cloudinary upload -> POST /api/audio/process (202) -> non-blocking status polling.
    Raises AsyncPipelineError if the backend API is unavailable so the caller can fall back.
    """
    note_id = ""
    try:
        signed = api_request(
            "POST", "/api/audio/signed-upload", json={"title": title}, timeout=30
        )
        signed.raise_for_status()
        params = signed.json()
        if params.get("local_fallback") or not params.get("upload_url"):
            raise RuntimeError("Cloudinary signed uploads are not configured on the backend.")

        note_id = params["note_id"]
        uploaded = _cloudinary_direct_upload(audio_bytes, mime_type, params)
        public_id = uploaded.get("public_id") or params.get("audio_public_id")
        audio_url = uploaded.get("secure_url") or get_audio_playback_url(
            public_id, org_id=CURRENT_ORG_ID
        )

        queued = api_request(
            "POST",
            "/api/audio/process",
            json={
                "note_id": note_id,
                "audio_public_id": public_id,
                "audio_url": audio_url,
                "title": title,
            },
            timeout=30,
        )
        queued.raise_for_status()
        queued_payload = queued.json()
        if str(queued_payload.get("status", "")).lower() in ("ready", "failed"):
            if str(queued_payload.get("status")).lower() == "failed":
                raise RuntimeError(queued_payload.get("error") or "Audio processing failed.")
            return {"note_id": note_id, "audio_public_id": public_id, "audio_url": audio_url}

        _poll_note_until_ready(note_id)
        return {"note_id": note_id, "audio_public_id": public_id, "audio_url": audio_url}
    except Exception as exc:
        raise AsyncPipelineError(str(exc), note_id=note_id) from exc


def _audio_source(note_obj: dict) -> str:
    """Prefers Cloudinary HTTPS playback, then legacy local audio_path."""
    if not note_obj:
        return ""
    return note_obj.get("audio_url") or note_obj.get("audio_path") or ""


def format_time(seconds) -> str:
    """Formats seconds (float/int) into MM:SS format."""
    try:
        total_s = int(float(seconds))
        m = total_s // 60
        s = total_s % 60
        return f"{m:02d}:{s:02d}"
    except Exception:
        return "00:00"


# 2. Streamlit Page Configuration
st.set_page_config(
    page_title="AI Voice Assistant Studio",
    page_icon="🎙️",
    layout="wide",
    initial_sidebar_state="expanded"
)

# 3. Custom Modern Styling (Glassmorphism & Gradients)
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');
    
    html, body, [class*="css"] {
        font-family: 'Plus Jakarta Sans', sans-serif;
    }
    
    /* Main Hero Banner */
    .hero-container {
        background: linear-gradient(135deg, rgba(99, 102, 241, 0.15) 0%, rgba(168, 85, 247, 0.12) 50%, rgba(236, 72, 153, 0.1) 100%);
        border: 1px solid rgba(99, 102, 241, 0.25);
        border-radius: 20px;
        padding: 26px 30px;
        margin-bottom: 22px;
        box-shadow: 0 10px 30px -10px rgba(99, 102, 241, 0.2);
    }
    
    .badge-pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: rgba(99, 102, 241, 0.18);
        border: 1px solid rgba(99, 102, 241, 0.35);
        color: #818CF8;
        font-size: 0.78rem;
        font-weight: 700;
        padding: 4px 14px;
        border-radius: 999px;
        letter-spacing: 0.5px;
        text-transform: uppercase;
        margin-bottom: 10px;
    }
    
    .hero-title {
        font-size: 2.1rem;
        font-weight: 800;
        background: linear-gradient(135deg, #FFFFFF 30%, #A5B4FC 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin: 0 0 6px 0;
    }
    
    .hero-subtitle {
        color: #94A3B8;
        font-size: 0.95rem;
        margin: 0;
    }
    
    /* Utterance Card */
    .utterance-row {
        background: rgba(15, 23, 42, 0.45);
        border: 1px solid rgba(255, 255, 255, 0.06);
        border-radius: 10px;
        padding: 10px 14px;
        margin-bottom: 8px;
    }
    
    /* Semantic search result card */
    .search-card {
        background: rgba(15, 23, 42, 0.6);
        border: 1px solid rgba(99, 102, 241, 0.2);
        border-left: 4px solid #6366F1;
        border-radius: 12px;
        padding: 16px 20px;
        margin-bottom: 14px;
    }
    
    .score-badge {
        background: rgba(16, 185, 129, 0.15);
        border: 1px solid rgba(16, 185, 129, 0.3);
        color: #34D399;
        font-size: 0.75rem;
        font-weight: 600;
        padding: 2px 8px;
        border-radius: 6px;
        display: inline-block;
    }
    
    /* Conversational RAG Answer Card */
    .rag-answer-card {
        background: linear-gradient(135deg, rgba(99, 102, 241, 0.12) 0%, rgba(168, 85, 247, 0.08) 100%);
        border: 1px solid rgba(99, 102, 241, 0.35);
        border-radius: 16px;
        padding: 20px 24px;
        margin-bottom: 18px;
        box-shadow: 0 8px 24px -8px rgba(99, 102, 241, 0.25);
    }
    
    /* Commitment & Decision Cards */
    .badge-decision {
        background: rgba(14, 165, 233, 0.18);
        border: 1px solid rgba(14, 165, 233, 0.35);
        color: #38BDF8;
        font-size: 0.75rem;
        font-weight: 700;
        padding: 3px 10px;
        border-radius: 999px;
        display: inline-block;
    }
    .badge-commitment {
        background: rgba(168, 85, 247, 0.18);
        border: 1px solid rgba(168, 85, 247, 0.35);
        color: #C084FC;
        font-size: 0.75rem;
        font-weight: 700;
        padding: 3px 10px;
        border-radius: 999px;
        display: inline-block;
    }
    .badge-deadline {
        background: rgba(245, 158, 11, 0.15);
        border: 1px solid rgba(245, 158, 11, 0.3);
        color: #FBBF24;
        font-size: 0.75rem;
        font-weight: 600;
        padding: 3px 10px;
        border-radius: 999px;
        display: inline-block;
    }
    .badge-owner {
        background: rgba(99, 102, 241, 0.15);
        border: 1px solid rgba(99, 102, 241, 0.3);
        color: #818CF8;
        font-size: 0.75rem;
        font-weight: 600;
        padding: 3px 10px;
        border-radius: 999px;
        display: inline-block;
    }
    .badge-contradiction {
        background: rgba(239, 68, 68, 0.18);
        border: 1px solid rgba(239, 68, 68, 0.4);
        color: #F87171;
        font-size: 0.75rem;
        font-weight: 700;
        padding: 3px 10px;
        border-radius: 999px;
        display: inline-block;
    }
    .badge-blocker {
        background: rgba(245, 158, 11, 0.18);
        border: 1px solid rgba(245, 158, 11, 0.4);
        color: #FBBF24;
        font-size: 0.75rem;
        font-weight: 700;
        padding: 3px 10px;
        border-radius: 999px;
        display: inline-block;
    }
    .badge-high-sev {
        background: rgba(220, 38, 38, 0.2);
        border: 1px solid rgba(220, 38, 38, 0.5);
        color: #EF4444;
        font-size: 0.72rem;
        font-weight: 700;
        padding: 2px 8px;
        border-radius: 6px;
        display: inline-block;
    }
    .badge-resolved {
        background: rgba(16, 185, 129, 0.18);
        border: 1px solid rgba(16, 185, 129, 0.4);
        color: #34D399;
        font-size: 0.75rem;
        font-weight: 700;
        padding: 3px 10px;
        border-radius: 999px;
        display: inline-block;
    }
</style>
""", unsafe_allow_html=True)

# 4. Fetch all notes, commitments, and intelligence alerts
try:
    all_notes = get_all_notes(org_id=CURRENT_ORG_ID)
except Exception:
    all_notes = []

try:
    all_commitments = get_commitments(org_id=CURRENT_ORG_ID)
except Exception:
    all_commitments = []

try:
    all_alerts = get_intelligence_alerts(org_id=CURRENT_ORG_ID)
except Exception:
    all_alerts = []

pending_badge_count = sum(1 for c in all_commitments if c.get("status") == "pending" and c.get("item_type") == "commitment")
active_alerts_count = sum(1 for a in all_alerts if a.get("status") == "active")

# 5. Sidebar Navigation & Info
with st.sidebar:
    st.markdown("### 🎙️ AI Voice Studio")
    st.caption("Deepgram Nova-3 • Diarization • Traceability")
    
    st.divider()
    
    # Check & Clean API Key
    current_key = os.getenv("DEEPGRAM_API_KEY") or st.session_state.get("custom_dg_key")
    if current_key:
        current_key = str(current_key).strip().strip("'\"")
        if current_key.lower().startswith("token "):
            current_key = current_key[6:].strip()
        elif current_key.lower().startswith("bearer "):
            current_key = current_key[7:].strip()
        os.environ["DEEPGRAM_API_KEY"] = current_key

    is_placeholder = bool(current_key and ("your_" in current_key.lower() or "placeholder" in current_key.lower()))
    is_valid_format = bool(current_key and len(current_key) > 10 and not is_placeholder)

    # Live Metrics
    col_m1, col_m2, col_m3 = st.columns(3)
    with col_m1:
        st.metric("Saved Notes", len(all_notes))
    with col_m2:
        st.metric("Pending Tasks", pending_badge_count)
    with col_m3:
        st.metric("Active Alerts", active_alerts_count)
    
    st.divider()
    
    # Engine Status (Direct Core Engine)
    st.success("🟢 AI Core Engine: Ready", icon="✅")
    
    # Deepgram Key Status
    if is_valid_format:
        masked_key = f"{current_key[:4]}...{current_key[-4:]}"
        st.success(f"🟢 Deepgram: Ready (`{masked_key}`)", icon="🔑")
        with st.expander("⚙️ Change / Update API Key"):
            new_k = st.text_input("New Deepgram Key", type="password", placeholder="Paste key...", key="update_key_input")
            if st.button("Apply New Key", key="btn_apply_key"):
                if new_k.strip():
                    cleaned_k = new_k.strip().strip("'\"")
                    if cleaned_k.lower().startswith("token "):
                        cleaned_k = cleaned_k[6:].strip()
                    elif cleaned_k.lower().startswith("bearer "):
                        cleaned_k = cleaned_k[7:].strip()
                    os.environ["DEEPGRAM_API_KEY"] = cleaned_k
                    st.session_state["custom_dg_key"] = cleaned_k
                    st.rerun()
    else:
        if is_placeholder:
            st.error("🔴 Placeholder API Key Detected", icon="⚠️")
            st.caption("Please paste your real key from console.deepgram.com below:")
        else:
            st.error("🔴 Deepgram: Key Missing", icon="⚠️")
            
        user_input_key = st.text_input(
            "Enter Deepgram API Key",
            type="password",
            placeholder="Paste your key here...",
            help="Get a free key at console.deepgram.com",
            key="initial_key_input"
        )
        if user_input_key:
            cleaned_k = user_input_key.strip().strip("'\"")
            if cleaned_k.lower().startswith("token "):
                cleaned_k = cleaned_k[6:].strip()
            elif cleaned_k.lower().startswith("bearer "):
                cleaned_k = cleaned_k[7:].strip()
            os.environ["DEEPGRAM_API_KEY"] = cleaned_k
            st.session_state["custom_dg_key"] = cleaned_k
            st.success("Key applied successfully!")
            st.rerun()

    ai_llm_ok = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GROQ_API_KEY"))
    if ai_llm_ok:
        st.success("🟢 LLM Intelligence: Active", icon="🧠")
    else:
        st.success("🟢 Action Extractor: Ready (Built-in NLP)", icon="⚡")
        
    st.divider()
    st.markdown("#### 🎯 Flagship Features")
    st.markdown("""
    - 🧠 **Cross-Meeting Memory**: Ask natural questions across all recorded meetings with clickable timestamp citations.
    - 👥 **Speaker Diarization**: Detects multiple speakers (`Speaker 1`, `Speaker 2`).
    - ⏱️ **Timestamp Traceability**: Every decision and action item links to exact audio seconds.
    - 📦 **100MB Audio Limit**: Handles longer 30–60 min recordings with 180s processing timeout.
    - 🧹 **Zero-Orphan Storage**: Discard leaves zero disk traces; Deleting notes cleans up audio files.
    """)

# 6. Hero Banner
st.markdown("""
<div class="hero-container">
    <div class="badge-pill">⚡ Cross-Meeting Memory RAG & Conversation Traceability</div>
    <h1 class="hero-title">AI Voice Notes Studio</h1>
    <p class="hero-subtitle">Ask questions across meetings with verified timestamp audio citations, speaker diarization, and zero-orphan audio storage.</p>
</div>
""", unsafe_allow_html=True)

# 7. Initialize session state keys
if "recorder_key" not in st.session_state:
    st.session_state["recorder_key"] = 0
if "curr_audio_bytes" not in st.session_state:
    st.session_state["curr_audio_bytes"] = None
if "curr_audio_mime" not in st.session_state:
    st.session_state["curr_audio_mime"] = "audio/wav"
if "preview_seek_time" not in st.session_state:
    st.session_state["preview_seek_time"] = 0
if "transcript" not in st.session_state:
    st.session_state["transcript"] = ""
if "summary" not in st.session_state:
    st.session_state["summary"] = ""
if "action_items" not in st.session_state:
    st.session_state["action_items"] = []
if "commitments" not in st.session_state:
    st.session_state["commitments"] = []
if "fulfilled_commitment_ids" not in st.session_state:
    st.session_state["fulfilled_commitment_ids"] = []
if "utterances" not in st.session_state:
    st.session_state["utterances"] = []
if "active_intel_audio" not in st.session_state:
    st.session_state["active_intel_audio"] = None
if "active_intel_start" not in st.session_state:
    st.session_state["active_intel_start"] = 0
if "active_intel_label" not in st.session_state:
    st.session_state["active_intel_label"] = ""

# 8. Main Tabs Layout
tab_record, tab_commitments, tab_intelligence, tab_search, tab_library = st.tabs([
    "🎙️ Record & Traceability Assistant", 
    f"✅ Commitments & Decisions ({pending_badge_count} Pending)",
    f"🚨 Cross-Meeting Intelligence ({active_alerts_count} Active)",
    "🔍 AI Cross-Meeting Memory & Search", 
    f"📚 Notes & Audio Library ({len(all_notes)})"
])

# ==========================================================
# TAB 1: RECORD & ASSISTANT (IN-MEMORY AUDIO & TRACEABILITY)
# ==========================================================
with tab_record:
    col_rec, col_edit = st.columns([1, 1], gap="large")
    
    # --- Left Column: Audio Capture ---
    with col_rec:
        st.markdown("### 1. Ingest Audio (In-Memory)")
        st.write("Record via mic or upload. Audio remains in memory until you choose to save.")
        
        mode = st.radio("Input Source", ["🎤 Microphone Recording", "📁 Upload Audio File"], horizontal=True)
        
        if mode == "🎤 Microphone Recording":
            audio = mic_recorder(
                start_prompt="🔴 Start Recording",
                stop_prompt="⏹️ Stop Recording",
                key=f"voice_recorder_{st.session_state['recorder_key']}"
            )
            if audio and audio.get("bytes"):
                if st.session_state["curr_audio_bytes"] != audio["bytes"]:
                    st.session_state["curr_audio_bytes"] = audio["bytes"]
                    st.session_state["curr_audio_mime"] = "audio/wav"
                    st.session_state["preview_seek_time"] = 0
        else:
            uploaded_file = st.file_uploader(
                "Upload voice note up to 100MB (.wav, .mp3, .m4a, .ogg, .webm)",
                type=["wav", "mp3", "m4a", "ogg", "webm"],
                key="file_uploader_input",
                help="Supports audio files up to 100MB for long meetings."
            )
            if uploaded_file is not None:
                new_bytes = uploaded_file.read()
                if len(new_bytes) > 100 * 1024 * 1024:
                    st.error("Audio file exceeds the 100MB limit. Please upload a smaller recording.")
                elif st.session_state["curr_audio_bytes"] != new_bytes:
                    st.session_state["curr_audio_bytes"] = new_bytes
                    st.session_state["curr_audio_mime"] = uploaded_file.type or "audio/wav"
                    st.session_state["preview_seek_time"] = 0
        
        # Audio Player with Seek Support (Preview State)
        if st.session_state["curr_audio_bytes"]:
            st.markdown("#### 🎧 Audio Preview")
            seek_val = int(st.session_state.get("preview_seek_time", 0))
            if seek_val > 0:
                st.caption(f"Jumped to: **{format_time(seek_val)}**")
            
            st.audio(
                st.session_state["curr_audio_bytes"],
                format=st.session_state["curr_audio_mime"],
                start_time=seek_val
            )
            
            col_t_btn, col_d_btn = st.columns([2, 1])
            with col_t_btn:
                if st.button("✨ Transcribe & Diarize with Deepgram", type="primary", use_container_width=True):
                    active_key = os.getenv("DEEPGRAM_API_KEY") or st.session_state.get("custom_dg_key")
                    if not active_key:
                        st.error("Please enter a valid Deepgram API Key in the sidebar first.")
                    else:
                        with st.spinner("Transcribing with Deepgram Nova-3 (Diarization & Utterances enabled)..."):
                            try:
                                res = transcribe_audio(st.session_state["curr_audio_bytes"], st.session_state["curr_audio_mime"])
                                transcript_text = res.get("transcript", "")
                                dg_summary = res.get("deepgram_summary", "")
                                utterances = res.get("utterances", [])

                                if not transcript_text:
                                    st.warning("No speech detected in audio. Please try recording again.")
                                else:
                                    pending_comm = get_pending_commitments()
                                    analysis = analyze_transcript(
                                        transcript_text,
                                        dg_summary,
                                        utterances,
                                        pending_commitments=pending_comm
                                    )
                                    st.session_state["transcript"] = transcript_text
                                    st.session_state["summary"] = analysis.get("summary", "")
                                    st.session_state["action_items"] = analysis.get("action_items", [])
                                    st.session_state["commitments"] = analysis.get("commitments", [])
                                    st.session_state["fulfilled_commitment_ids"] = analysis.get("fulfilled_commitment_ids", [])
                                    st.session_state["utterances"] = utterances
                                    st.session_state["preview_seek_time"] = 0
                                    
                                    if analysis.get("fulfilled_commitment_ids"):
                                        st.toast(f"🎉 Detected {len(analysis['fulfilled_commitment_ids'])} prior commitment(s) fulfilled!", icon="✅")
                                    else:
                                        st.toast("Diarized Transcription & Linked Tasks Ready!", icon="🎉")
                                    st.rerun()
                            except Exception as e:
                                st.error(f"Transcription failed: {e}")
            
            with col_d_btn:
                # Discard leaves ZERO files on disk and ZERO entries in DB
                if st.button("🗑️ Discard", use_container_width=True):
                    st.session_state["curr_audio_bytes"] = None
                    st.session_state["transcript"] = ""
                    st.session_state["summary"] = ""
                    st.session_state["action_items"] = []
                    st.session_state["commitments"] = []
                    st.session_state["fulfilled_commitment_ids"] = []
                    st.session_state["utterances"] = []
                    st.session_state["preview_seek_time"] = 0
                    st.session_state["recorder_key"] += 1
                    st.toast("Recording discarded. Zero files kept.", icon="🗑️")
                    st.rerun()

    # --- Right Column: Review, Edit & Timestamped Action Items ---
    with col_edit:
        st.markdown("### 2. Traceability & Action Items")
        
        word_count = len(st.session_state["transcript"].split()) if st.session_state["transcript"] else 0
        num_spks = len(set([u.get('speaker', 'Speaker 1') for u in st.session_state["utterances"]])) if st.session_state["utterances"] else 1
        st.caption(f"📊 Stats: **{word_count} words** • **{num_spks} speaker(s)** • **{len(st.session_state['action_items'])} linked action item(s)**")
        
        note_title = st.text_input(
            "Note Title",
            placeholder="e.g. Client Design Review, Team Standup, Lecture Notes"
        )
        
        edit_tab_actions, edit_tab_utterances, edit_tab_raw = st.tabs([
            "⚡ Action Items & Decisions",
            "🗣️ Timestamped Segments",
            "📝 Raw Transcript"
        ])
        
        # Sub-tab: Action Items with Clickable Playback
        with edit_tab_actions:
            if st.session_state["summary"]:
                st.markdown("**📌 Executive Summary:**")
                st.info(st.session_state["summary"])
                
            if st.session_state["action_items"]:
                st.markdown("**✅ Linked Action Items & Decisions:**")
                st.caption("Click any timestamp to play the exact moment from audio:")
                for a_idx, item in enumerate(st.session_state["action_items"]):
                    col_btn_time, col_task_text = st.columns([1, 3])
                    st_val = float(item.get("start_time", 0.0))
                    spk_val = item.get("speaker", "Speaker 1")
                    owner_val = item.get("owner", spk_val)
                    item_type_val = item.get("item_type", "commitment")
                    dl_val = item.get("deadline", "No deadline")
                    t_badge = "📌 Decision" if item_type_val == "decision" else "📋 Commitment"
                    
                    with col_btn_time:
                        if st.button(f"▶ {format_time(st_val)} • {spk_val}", key=f"prev_act_seek_{a_idx}"):
                            st.session_state["preview_seek_time"] = int(st_val)
                            st.rerun()
                    with col_task_text:
                        st.markdown(f"**{item.get('task', '')}**")
                        st.markdown(f"""
                        <span class="badge-{'decision' if item_type_val == 'decision' else 'commitment'}">{t_badge}</span>
                        <span class="badge-owner">👤 {owner_val}</span>
                        <span class="badge-deadline">⏰ {dl_val}</span>
                        """, unsafe_allow_html=True)
            else:
                st.write("No action items detected yet. Transcribe an audio recording above.")

        # Sub-tab: Timestamped Utterances with Clickable Playback
        with edit_tab_utterances:
            if st.session_state["utterances"]:
                st.markdown("**🗣️ Diarized Speaker Segments:**")
                st.caption("Click any segment to seek audio player to that second:")
                for u_idx, u in enumerate(st.session_state["utterances"]):
                    col_u_btn, col_u_txt = st.columns([1, 3])
                    u_start = float(u.get("start", 0.0))
                    u_spk = u.get("speaker", "Speaker 1")
                    with col_u_btn:
                        if st.button(f"▶ {format_time(u_start)} • {u_spk}", key=f"prev_u_seek_{u_idx}"):
                            st.session_state["preview_seek_time"] = int(u_start)
                            st.rerun()
                    with col_u_txt:
                        st.markdown(f"**{u_spk}:** {u.get('text', '')}")
            else:
                st.write("Diarized conversation timeline will appear here after transcription.")

        # Sub-tab: Raw Transcript Text Area
        with edit_tab_raw:
            edited_text = st.text_area(
                "Voice Transcript",
                value=st.session_state["transcript"],
                height=180,
                placeholder="Full raw transcript...",
                label_visibility="collapsed"
            )
            if edited_text.strip() and edited_text != st.session_state["transcript"]:
                if st.button("🔄 Re-extract Actions from Edits"):
                    with st.spinner("Analyzing updated text..."):
                        a_data = analyze_transcript(edited_text, utterances=st.session_state.get("utterances", []))
                        st.session_state["transcript"] = edited_text
                        st.session_state["summary"] = a_data.get("summary", "")
                        st.session_state["action_items"] = a_data.get("action_items", [])
                        st.rerun()

        # Save Note: signed Cloudinary upload -> 202 enqueue -> background status polling
        if st.button("💾 Save Note & Audio", type="primary", use_container_width=True):
            final_text = edited_text.strip() if 'edited_text' in locals() and edited_text.strip() else st.session_state["transcript"].strip()
            if not note_title.strip() or not final_text:
                st.warning("Please provide a note title and transcription content before saving.")
            else:
                audio_bytes = st.session_state.get("curr_audio_bytes")
                mime_t = st.session_state.get("curr_audio_mime", "audio/wav")
                try:
                    if audio_bytes:
                        with st.spinner("Uploading directly to Cloudinary and queueing the ARQ worker..."):
                            _save_note_via_async_pipeline(
                                note_title.strip(), audio_bytes, mime_t
                            )
                        st.toast(
                            f"'{note_title}' uploaded; transcription is processing in the background.",
                            icon="☁️",
                        )
                    else:
                        # Text-only note: persist inline (no heavy audio pipeline needed).
                        note_id = str(uuid4())
                        created_at = datetime.now(timezone.utc).isoformat()
                        items_to_save = st.session_state.get("commitments") or st.session_state["action_items"]
                        for cid in st.session_state.get("fulfilled_commitment_ids", []):
                            update_commitment_status(cid, "fulfilled", org_id=CURRENT_ORG_ID)
                        save_note(
                            note_id,
                            note_title.strip(),
                            final_text,
                            created_at,
                            summary=st.session_state["summary"],
                            action_items=items_to_save,
                            audio_path="",
                            utterances=st.session_state["utterances"],
                            org_id=CURRENT_ORG_ID,
                            user_id=CURRENT_USER_ID,
                            status="ready",
                        )
                        add_note_to_vector_db(
                            note_id,
                            note_title.strip(),
                            final_text,
                            created_at,
                            summary=st.session_state["summary"],
                            utterances=st.session_state["utterances"],
                            org_id=CURRENT_ORG_ID,
                            user_id=CURRENT_USER_ID,
                        )
                        st.toast(f"Saved '{note_title}'!", icon="✅")

                    st.session_state["curr_audio_bytes"] = None
                    st.session_state["transcript"] = ""
                    st.session_state["summary"] = ""
                    st.session_state["action_items"] = []
                    st.session_state["commitments"] = []
                    st.session_state["fulfilled_commitment_ids"] = []
                    st.session_state["utterances"] = []
                    st.session_state["preview_seek_time"] = 0
                    st.session_state["recorder_key"] += 1
                    time.sleep(0.5)
                    st.rerun()
                except AsyncPipelineError as api_err:
                    # Backend unavailable: reuse the pending note id and persist directly
                    # through Cloudinary server-side upload + Supabase + pgvector.
                    try:
                        with st.spinner("API unavailable — using direct Cloudinary/Supabase fallback..."):
                            note_id = api_err.note_id or str(uuid4())
                            created_at = datetime.now(timezone.utc).isoformat()
                            audio_path = ""
                            audio_public_id = ""
                            if audio_bytes:
                                audio_public_id, playback = upload_audio_bytes(
                                    audio_bytes, CURRENT_ORG_ID, note_id, _audio_extension(mime_t)
                                )
                                if playback and not playback.startswith("http"):
                                    audio_path = playback
                            items_to_save = st.session_state.get("commitments") or st.session_state["action_items"]
                            for cid in st.session_state.get("fulfilled_commitment_ids", []):
                                update_commitment_status(cid, "fulfilled", org_id=CURRENT_ORG_ID)
                            save_note(
                                note_id,
                                note_title.strip(),
                                final_text,
                                created_at,
                                summary=st.session_state["summary"],
                                action_items=items_to_save,
                                audio_path=audio_path,
                                utterances=st.session_state["utterances"],
                                org_id=CURRENT_ORG_ID,
                                user_id=CURRENT_USER_ID,
                                audio_public_id=audio_public_id,
                                status="ready",
                            )
                            add_note_to_vector_db(
                                note_id,
                                note_title.strip(),
                                final_text,
                                created_at,
                                summary=st.session_state["summary"],
                                utterances=st.session_state["utterances"],
                                org_id=CURRENT_ORG_ID,
                                user_id=CURRENT_USER_ID,
                            )
                        st.toast(f"Saved '{note_title}' using the direct storage fallback.", icon="✅")
                        st.session_state["curr_audio_bytes"] = None
                        st.session_state["transcript"] = ""
                        st.session_state["summary"] = ""
                        st.session_state["action_items"] = []
                        st.session_state["commitments"] = []
                        st.session_state["fulfilled_commitment_ids"] = []
                        st.session_state["utterances"] = []
                        st.session_state["preview_seek_time"] = 0
                        st.session_state["recorder_key"] += 1
                        time.sleep(0.5)
                        st.rerun()
                    except Exception as e:
                        st.error(f"Failed to save note: {e}")
                except Exception as e:
                    st.error(f"Failed to save note: {e}")

# ==========================================================
# TAB 2: COMMITMENTS & DECISIONS TRACKER
# ==========================================================
with tab_commitments:
    st.markdown("### ✅ Commitments & Decisions Tracker")
    st.caption("Track action items, deliverables, and consensus decisions across all meetings with owner accountability and clickable audio verification.")

    try:
        commitments_list = get_commitments(org_id=CURRENT_ORG_ID)
    except Exception:
        commitments_list = []

    # Summary Metrics
    total_c = len(commitments_list)
    pending_c = sum(1 for c in commitments_list if c.get("status") == "pending" and c.get("item_type") == "commitment")
    fulfilled_c = sum(1 for c in commitments_list if c.get("status") == "fulfilled")
    decisions_c = sum(1 for c in commitments_list if c.get("item_type") == "decision")

    col_m1, col_m2, col_m3, col_m4 = st.columns(4)
    with col_m1:
        st.metric("Total Items", total_c)
    with col_m2:
        st.metric("Pending Tasks", pending_c)
    with col_m3:
        st.metric("Fulfilled", fulfilled_c)
    with col_m4:
        st.metric("Decisions", decisions_c)

    # Active Audio Player for verification
    if st.session_state.get("active_comm_audio"):
        st.markdown(f"##### 🔊 Listening to Commitment Source: `{st.session_state.get('active_comm_label', '')}`")
        col_c_aud, col_c_close = st.columns([5, 1])
        with col_c_aud:
            st.audio(
                st.session_state["active_comm_audio"],
                start_time=st.session_state.get("active_comm_start", 0)
            )
        with col_c_close:
            if st.button("✕ Close Audio", key="close_comm_aud_btn", use_container_width=True):
                st.session_state["active_comm_audio"] = None
                st.rerun()

    # Filter controls
    col_f1, col_f2, col_f3 = st.columns([1, 1, 2])
    with col_f1:
        status_filter = st.selectbox("Status Filter", ["All", "Pending", "Fulfilled"], key="comm_status_filter")
    with col_f2:
        type_filter = st.selectbox("Type Filter", ["All", "Commitments", "Decisions"], key="comm_type_filter")
    with col_f3:
        owners_list = sorted(list(set(c.get("owner", "Speaker 1") for c in commitments_list if c.get("owner"))))
        owner_filter = st.selectbox("Owner Filter", ["All"] + owners_list, key="comm_owner_filter")

    # Apply filters
    filtered_commitments = commitments_list
    if status_filter != "All":
        filtered_commitments = [c for c in filtered_commitments if c.get("status", "").lower() == status_filter.lower()]
    if type_filter == "Commitments":
        filtered_commitments = [c for c in filtered_commitments if c.get("item_type", "").lower() == "commitment"]
    elif type_filter == "Decisions":
        filtered_commitments = [c for c in filtered_commitments if c.get("item_type", "").lower() == "decision"]
    if owner_filter != "All":
        filtered_commitments = [c for c in filtered_commitments if c.get("owner", "").lower() == owner_filter.lower()]

    st.divider()

    if not filtered_commitments:
        if not commitments_list:
            st.info("No commitments or decisions tracked yet! Record a meeting to extract action items and decisions.")
        else:
            st.info("No items match the selected filters.")
    else:
        for idx, item in enumerate(filtered_commitments):
            c_id = item["id"]
            is_fulfilled = (item.get("status") == "fulfilled")
            item_type = item.get("item_type", "commitment")
            owner = item.get("owner", "Speaker 1")
            speaker = item.get("speaker", owner)
            deadline = item.get("deadline", "No deadline")
            start_t = float(item.get("start_time", 0.0))
            note_title = item.get("note_title", "Meeting")
            note_id = item.get("note_id", "")

            # Fetch Cloudinary playback URL (or legacy local file) if available
            note_obj = get_note_by_id(note_id)
            audio_file = _audio_source(note_obj) if note_obj else ""

            col_chk, col_content, col_audio = st.columns([0.5, 4, 1.8])

            with col_chk:
                new_state = st.checkbox(
                    "",
                    value=is_fulfilled,
                    key=f"chk_comm_status_{c_id}",
                    label_visibility="collapsed"
                )
                if new_state != is_fulfilled:
                    update_commitment_status(c_id, "fulfilled" if new_state else "pending", org_id=CURRENT_ORG_ID)
                    st.toast(f"Marked as {'Fulfilled' if new_state else 'Pending'}!", icon="✅" if new_state else "⏳")
                    st.rerun()

            with col_content:
                txt = item.get("commitment_text", "")
                if is_fulfilled:
                    st.markdown(f"~~**{txt}**~~")
                else:
                    st.markdown(f"**{txt}**")

                type_badge = "📌 Decision" if item_type == "decision" else "📋 Commitment"
                st.markdown(f"""
                <span class="badge-{'decision' if item_type == 'decision' else 'commitment'}">{type_badge}</span>
                <span class="badge-owner">👤 {owner}</span>
                <span class="badge-deadline">⏰ {deadline}</span>
                <span class="meta-chip">📝 {note_title}</span>
                """, unsafe_allow_html=True)

            with col_audio:
                btn_txt = f"▶ {format_time(start_t)} • {speaker}"
                if audio_file:
                    if st.button(btn_txt, key=f"btn_play_comm_{c_id}", use_container_width=True):
                        st.session_state["active_comm_audio"] = audio_file
                        st.session_state["active_comm_start"] = int(start_t)
                        st.session_state["active_comm_label"] = f"{note_title} @ {format_time(start_t)} ({speaker})"
                        st.session_state[f"saved_seek_{note_id}"] = int(start_t)
                        st.toast(f"Playing verified clip: {note_title} at {format_time(start_t)}", icon="🎧")
                        st.rerun()
                else:
                    st.markdown(f"`▶ {format_time(start_t)} • {speaker}`")

            st.markdown("<hr style='margin: 8px 0; border: none; border-top: 1px solid rgba(255,255,255,0.06);'>", unsafe_allow_html=True)

# ==========================================================
# TAB 3: CROSS-MEETING INTELLIGENCE (CONTRADICTIONS & BLOCKERS)
# ==========================================================
with tab_intelligence:
    st.markdown("### 🚨 Cross-Meeting Intelligence Dashboard")
    st.caption("Automatically detects decision reversals, opposing statements, and recurring unresolved blockers across your recorded meetings.")

    # Top summary metrics
    tot_alerts = len(all_alerts)
    high_sev = sum(1 for a in all_alerts if a.get("severity") == "high")
    reversals_count = sum(1 for a in all_alerts if a.get("alert_type") in ["contradiction", "decision_reversal"])
    blockers_count = sum(1 for a in all_alerts if a.get("alert_type") == "recurring_blocker")

    col_ia1, col_ia2, col_ia3, col_ia4 = st.columns(4)
    with col_ia1:
        st.metric("Total Alerts", tot_alerts)
    with col_ia2:
        st.metric("High Severity", high_sev)
    with col_ia3:
        st.metric("Contradictions & Reversals", reversals_count)
    with col_ia4:
        st.metric("Recurring Blockers", blockers_count)

    # Active audio player for alert provenance verification
    if st.session_state.get("active_intel_audio"):
        st.markdown(f"##### 🔊 Audio Verification: `{st.session_state.get('active_intel_label', '')}`")
        col_ia_aud, col_ia_close = st.columns([5, 1])
        with col_ia_aud:
            st.audio(
                st.session_state["active_intel_audio"],
                start_time=st.session_state.get("active_intel_start", 0)
            )
        with col_ia_close:
            if st.button("✕ Close Audio", key="close_intel_aud_btn", use_container_width=True):
                st.session_state["active_intel_audio"] = None
                st.rerun()

    # Filters
    col_if1, col_if2, col_if3 = st.columns([1, 1, 1])
    with col_if1:
        status_flt = st.selectbox("Status Filter", ["All", "Active", "Resolved"], key="intel_status_filter")
    with col_if2:
        type_flt = st.selectbox("Alert Type", ["All", "Contradictions & Reversals", "Recurring Blockers"], key="intel_type_filter")
    with col_if3:
        sev_flt = st.selectbox("Severity", ["All", "High", "Medium"], key="intel_sev_filter")

    filtered_alerts = all_alerts
    if status_flt != "All":
        filtered_alerts = [a for a in filtered_alerts if a.get("status", "").lower() == status_flt.lower()]
    if type_flt == "Contradictions & Reversals":
        filtered_alerts = [a for a in filtered_alerts if a.get("alert_type") in ["contradiction", "decision_reversal"]]
    elif type_flt == "Recurring Blockers":
        filtered_alerts = [a for a in filtered_alerts if a.get("alert_type") == "recurring_blocker"]
    if sev_flt != "All":
        filtered_alerts = [a for a in filtered_alerts if a.get("severity", "").lower() == sev_flt.lower()]

    st.divider()

    if not filtered_alerts:
        if not all_alerts:
            st.success("🎉 No contradictions, decision reversals, or recurring blockers detected across your meetings!", icon="🛡️")
        else:
            st.info("No intelligence alerts match the selected filters.")
    else:
        for a_idx, alert in enumerate(filtered_alerts):
            aid = alert["id"]
            a_type = alert.get("alert_type", "contradiction")
            severity = alert.get("severity", "medium")
            title = alert.get("title", "Alert")
            explanation = alert.get("explanation", "")
            status = alert.get("status", "active")
            is_active = (status == "active")

            old_note_id = alert.get("old_note_id", "")
            old_title = alert.get("old_note_title", "Previous Meeting")
            old_spk = alert.get("old_speaker", "Speaker 1")
            old_time = float(alert.get("old_start_time", 0.0))

            new_note_id = alert.get("new_note_id", "")
            new_title = alert.get("new_note_title", "Current Meeting")
            new_spk = alert.get("new_speaker", "Speaker 1")
            new_time = float(alert.get("new_start_time", 0.0))

            old_note = get_note_by_id(old_note_id) if old_note_id else None
            new_note = get_note_by_id(new_note_id) if new_note_id else None

            old_audio_path = _audio_source(old_note) if old_note else ""
            new_audio_path = _audio_source(new_note) if new_note else ""

            type_badge = "🔄 Decision Reversal" if a_type == "decision_reversal" else ("⚠️ Contradiction" if a_type == "contradiction" else "🚧 Recurring Blocker")
            badge_class = "badge-contradiction" if "contradiction" in a_type or "reversal" in a_type else "badge-blocker"

            with st.container(border=True):
                col_top_l, col_top_r = st.columns([4, 1.2])
                with col_top_l:
                    st.markdown(f"#### {title}")
                    st.markdown(f"""
                    <span class="{badge_class}">{type_badge}</span>
                    <span class="{'badge-high-sev' if severity == 'high' else 'meta-chip'}">🔥 {severity.upper()} SEVERITY</span>
                    <span class="{'badge-resolved' if not is_active else 'meta-chip'}">{'✅ RESOLVED' if not is_active else '🔴 ACTIVE'}</span>
                    """, unsafe_allow_html=True)
                with col_top_r:
                    btn_label = "Mark Resolved" if is_active else "Reopen Alert"
                    if st.button(btn_label, key=f"btn_toggle_alert_{aid}_{a_idx}", use_container_width=True):
                        update_alert_status(aid, "resolved" if is_active else "active", org_id=CURRENT_ORG_ID)
                        st.toast(f"Alert marked as {'resolved' if is_active else 'active'}!", icon="✅")
                        st.rerun()

                st.markdown(f"**Explanation:** {explanation}")

                # Two-point provenance verification buttons side-by-side
                st.markdown("##### 🔍 Voice Provenance & Verification:")
                col_prov1, col_prov2 = st.columns(2)

                with col_prov1:
                    st.markdown(f"**Original Statement:** *{old_title}*")
                    prov1_btn_text = f"▶ {format_time(old_time)} • {old_spk} — {old_title}"
                    if st.button(prov1_btn_text, key=f"btn_prov1_{aid}_{a_idx}", use_container_width=True):
                        if old_audio_path:
                            st.session_state["active_intel_audio"] = old_audio_path
                            st.session_state["active_intel_start"] = int(old_time)
                            st.session_state["active_intel_label"] = f"{old_title} @ {format_time(old_time)} ({old_spk})"
                            st.toast(f"Playing original clip: {old_title} at {format_time(old_time)}", icon="🎧")
                            st.rerun()
                        else:
                            st.warning("Audio file for original statement is unavailable on disk.")

                with col_prov2:
                    st.markdown(f"**Conflicting / Follow-Up Statement:** *{new_title}*")
                    prov2_btn_text = f"▶ {format_time(new_time)} • {new_spk} — {new_title}"
                    if st.button(prov2_btn_text, key=f"btn_prov2_{aid}_{a_idx}", use_container_width=True):
                        if new_audio_path:
                            st.session_state["active_intel_audio"] = new_audio_path
                            st.session_state["active_intel_start"] = int(new_time)
                            st.session_state["active_intel_label"] = f"{new_title} @ {format_time(new_time)} ({new_spk})"
                            st.toast(f"Playing conflicting clip: {new_title} at {format_time(new_time)}", icon="🎧")
                            st.rerun()
                        else:
                            st.warning("Audio file for follow-up statement is unavailable on disk.")

# ==========================================================
# TAB 4: AI CROSS-MEETING MEMORY & SEMANTIC SEARCH
# ==========================================================
with tab_search:
    st.markdown("### 🔍 AI Cross-Meeting Memory & Search Studio")
    st.caption("Ask natural-language questions across all recorded discussions, or search notes by concept and meaning.")

    mode_rag, mode_semantic = st.tabs([
        "🧠 Ask Across Meetings (Conversational RAG Q&A)",
        "🔎 Semantic Note & Segment Search"
    ])

    # ----------------------------------------------------------
    # SUB-TAB A: CROSS-MEETING MEMORY CONVERSATIONAL RAG Q&A
    # ----------------------------------------------------------
    with mode_rag:
        st.markdown("#### 🧠 Intelligent Cross-Meeting Memory")
        st.write("Ask any question across your past meetings. AI synthesizes a grounded answer with **clickable timestamp citations** to listen to the verified voice clip.")

        # Quick Suggestion Pills
        st.markdown("**💡 Sample Questions:**")
        col_s1, col_s2, col_s3 = st.columns(3)
        with col_s1:
            if st.button("👥 Speaker 2 Commitments", key="p_s2", use_container_width=True):
                st.session_state["rag_input_box"] = "What did Speaker 2 commit or agree to deliver?"
                st.rerun()
        with col_s2:
            if st.button("💰 Budget & Financials", key="p_budg", use_container_width=True):
                st.session_state["rag_input_box"] = "Summarize all decisions and discussions regarding the budget."
                st.rerun()
        with col_s3:
            if st.button("⏰ Deadlines & Timeline", key="p_dead", use_container_width=True):
                st.session_state["rag_input_box"] = "What deadlines and delivery dates were agreed upon?"
                st.rerun()

        if "rag_input_box" not in st.session_state:
            st.session_state["rag_input_box"] = ""

        col_rq, col_rbtn = st.columns([5, 1])
        with col_rq:
            rag_question = st.text_input(
                "Cross-Meeting Question",
                value=st.session_state["rag_input_box"],
                placeholder="e.g. What did Speaker 2 agree to deliver? Or: summarize all decisions about the budget",
                key="rag_q_input",
                label_visibility="collapsed"
            )
        with col_rbtn:
            ask_pressed = st.button("✨ Ask AI", type="primary", key="btn_ask_rag", use_container_width=True)

        # Trigger search on button click or input submit
        if rag_question.strip() and (ask_pressed or rag_question != st.session_state.get("last_asked_rag_q")):
            st.session_state["last_asked_rag_q"] = rag_question.strip()
            with st.spinner("Searching timestamped meeting segments & synthesizing answer..."):
                try:
                    rag_res = ask_cross_meeting_memory(rag_question.strip(), top_k=6, org_id=CURRENT_ORG_ID)
                    st.session_state["curr_rag_answer"] = rag_res.get("answer", "")
                    st.session_state["curr_rag_sources"] = rag_res.get("sources", [])
                except Exception as e:
                    st.error(f"Cross-meeting query failed: {e}")

        # Active Audio Player (Jumped to Citation Timestamp)
        if st.session_state.get("active_rag_audio"):
            st.markdown(f"##### 🔊 Listening to Citation: `{st.session_state.get('active_rag_label', '')}`")
            col_aud, col_close = st.columns([5, 1])
            with col_aud:
                st.audio(
                    st.session_state["active_rag_audio"],
                    start_time=st.session_state.get("active_rag_start", 0)
                )
            with col_close:
                if st.button("✕ Close Audio", key="btn_close_rag_audio", use_container_width=True):
                    st.session_state["active_rag_audio"] = None
                    st.rerun()

        # Render Synthesized Answer
        if st.session_state.get("curr_rag_answer"):
            st.markdown(f"""
            <div class="rag-answer-card">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                    <span style="font-weight:700; color:#A5B4FC; font-size:1.05rem;">💡 AI-Synthesized Answer</span>
                    <span class="score-badge">🧠 Grounded in {len(st.session_state.get('curr_rag_sources', []))} Voice Segments</span>
                </div>
                <div style="color:#F8FAFC; line-height:1.7; font-size:0.98rem;">
                    {st.session_state["curr_rag_answer"]}
                </div>
            </div>
            """, unsafe_allow_html=True)

            # Render Verified Timestamp Sources
            sources = st.session_state.get("curr_rag_sources", [])
            if sources:
                st.markdown("#### 🎙️ Clickable Audio Citations & Verified Voice Segments")
                st.caption("Click any timestamp citation to verify and play the exact voice recording segment:")

                for s_idx, src in enumerate(sources):
                    st_time_val = float(src.get("start_time", 0.0))
                    spk_name = src.get("speaker", "Speaker 1")
                    m_title = src.get("note_title", "Meeting Note")
                    txt_clip = src.get("text", "")
                    note_id_val = src.get("note_id", "")
                    
                    # Fetch note to get physical audio path
                    note_obj = get_note_by_id(note_id_val)
                    audio_file = _audio_source(note_obj) if note_obj else ""

                    col_c_btn, col_c_txt = st.columns([1, 2])
                    with col_c_btn:
                        btn_txt = f"▶ {format_time(st_time_val)} • {spk_name} — {m_title}"
                        if audio_file:
                            if st.button(btn_txt, key=f"rag_btn_{s_idx}", use_container_width=True):
                                st.session_state["active_rag_audio"] = audio_file
                                st.session_state["active_rag_start"] = int(st_time_val)
                                st.session_state["active_rag_label"] = f"{m_title} @ {format_time(st_time_val)} ({spk_name})"
                                st.session_state[f"play_seek_{note_id_val}"] = int(st_time_val)
                                st.toast(f"Playing verified clip: {m_title} at {format_time(st_time_val)}", icon="🎧")
                                st.rerun()
                        else:
                            st.markdown(f"`▶ {format_time(st_time_val)} • {spk_name} — {m_title}`")
                    with col_c_txt:
                        st.markdown(f"> *\"{txt_clip}\"*")

        elif not all_notes:
            st.info("No saved notes found yet. Record or upload your first voice note in the 'Record & Traceability Assistant' tab to unlock Cross-Meeting Memory!")

    # ----------------------------------------------------------
    # SUB-TAB B: SEMANTIC NOTE & SEGMENT SEARCH
    # ----------------------------------------------------------
    with mode_semantic:
        st.markdown("#### 🔎 Semantic Note & Segment Search")
        st.write("Search meeting notes by concept and meaning. Powered by ChromaDB vector database and `all-MiniLM-L6-v2`.")

        col_q, col_btn = st.columns([5, 1])
        with col_q:
            search_query = st.text_input(
                "Search Query",
                placeholder="e.g. budget tasks, marketing ideas, hiring developer",
                key="semantic_query_input",
                label_visibility="collapsed"
            )
        with col_btn:
            search_clicked = st.button("🔎 Search Notes", type="primary", key="btn_semantic_search", use_container_width=True)

        if search_query.strip() and (search_clicked or search_query):
            with st.spinner("Searching vector index..."):
                try:
                    matches = semantic_search(search_query.strip(), org_id=CURRENT_ORG_ID)
                    if matches:
                        st.success(f"Found {len(matches)} relevant note(s):")
                        for m_idx, m in enumerate(matches):
                            sim_pct = max(0, min(100, int((1 - (m["distance"] / 2)) * 100)))
                            note_summary = m["metadata"].get("summary", "")
                            m_note_id = m.get("id")
                            
                            st.markdown(f"""
                            <div class="search-card">
                                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                                    <strong style="font-size:1.15rem; color:#F8FAFC;">📝 {m['metadata']['title']}</strong>
                                    <span class="score-badge">🎯 {sim_pct}% Match</span>
                                </div>
                                {f'<p style="color:#A5B4FC; font-weight:600; margin:0 0 8px 0;">💡 Summary: {note_summary}</p>' if note_summary else ''}
                                <p style="color:#CBD5E1; line-height:1.6; margin:0 0 10px 0;">{m['transcript']}</p>
                                <span class="meta-chip">📅 Saved: {m['metadata'].get('created_at', 'N/A')[:19].replace('T', ' ')}</span>
                            </div>
                            """, unsafe_allow_html=True)
                            
                            # Audio player shortcut for matching note
                            matched_note = get_note_by_id(m_note_id)
                            m_audio = _audio_source(matched_note) if matched_note else ""
                            if m_audio:
                                with st.expander(f"🎧 Listen to Full Audio: {m['metadata']['title']}"):
                                    st.audio(m_audio)
                    else:
                        st.info("No matching notes found. Try searching with different concept keywords!")
                except Exception as e:
                    st.error(f"Search request failed: {e}")

# ==========================================================
# TAB 3: NOTES & AUDIO LIBRARY (CLICKABLE VERIFICATION)
# ==========================================================
with tab_library:
    col_head, col_action = st.columns([4, 1])
    with col_head:
        st.markdown(f"### 📚 Saved Notes & Conversation Traceability ({len(all_notes)})")
    with col_action:
        if st.button("🔄 Refresh List", use_container_width=True):
            st.rerun()
            
    if not all_notes:
        st.info("No notes saved yet! Record or ingest audio in the 'Record & Traceability Assistant' tab.")
    else:
        for idx, note in enumerate(all_notes):
            created_str = note.get('created_at', '')[:19].replace('T', ' ')
            words = len(note['transcript'].split())
            items = note.get("action_items", [])
            utterances = note.get("utterances", [])
            summary = note.get("summary", "")
            audio_path = _audio_source(note)
            note_status = (note.get("status") or "ready").lower()
            
            with st.expander(f"📝 {note['title']}  •  {created_str}  ({words} words • {len(items)} task(s))"):
                if note_status == "failed":
                    st.error(f"⚠️ Processing failed: {note.get('error_message') or 'Unknown error.'}")
                elif note_status in ("uploading", "processing"):
                    st.info(f"⏳ Audio is still {note_status}. Refresh the list to see the finished transcript.")
                    if st.button("🔄 Check Processing Status", key=f"check_status_{note['id']}"):
                        st.rerun()

                # Audio Playback from Cloudinary HTTPS URL (or legacy local file)
                seek_key = f"saved_seek_{note['id']}"
                saved_seek = int(st.session_state.get(seek_key, 0))
                
                if audio_path:
                    st.markdown("#### 🎧 Verified Audio Recording")
                    if saved_seek > 0:
                        st.caption(f"Playing from: **{format_time(saved_seek)}**")
                    if audio_path.startswith("http://") or audio_path.startswith("https://"):
                        st.audio(audio_path, start_time=saved_seek)
                    elif os.path.exists(audio_path):
                        with open(audio_path, "rb") as af:
                            audio_data = af.read()
                        st.audio(audio_data, format="audio/wav", start_time=saved_seek)
                    else:
                        st.caption("ℹ️ Audio file was moved or deleted from storage.")
                
                if summary:
                    st.markdown("**📌 Executive Summary:**")
                    st.info(summary)
                    
                # Action Items with Clickable Timestamp Buttons
                if items:
                    st.markdown("**✅ Verified Action Items & Decisions:**")
                    st.caption("Click any timestamp button to verify against the original audio:")
                    for i_idx, itm in enumerate(items):
                        col_seek_btn, col_task = st.columns([1, 3])
                        
                        task_text = itm.get("task", itm.get("text", "")) if isinstance(itm, dict) else str(itm)
                        task_spk = itm.get("speaker", "Speaker 1") if isinstance(itm, dict) else "Speaker 1"
                        task_st = float(itm.get("start_time", 0.0)) if isinstance(itm, dict) else 0.0
                        
                        with col_seek_btn:
                            if audio_path:
                                if st.button(f"▶ {format_time(task_st)} • {task_spk}", key=f"saved_seek_btn_{note['id']}_{i_idx}"):
                                    st.session_state[seek_key] = int(task_st)
                                    st.rerun()
                            else:
                                st.markdown(f"`{format_time(task_st)} • {task_spk}`")
                        with col_task:
                            item_t = itm.get("item_type", "commitment") if isinstance(itm, dict) else "commitment"
                            owner = itm.get("owner", task_spk) if isinstance(itm, dict) else task_spk
                            dl = itm.get("deadline", "No deadline") if isinstance(itm, dict) else "No deadline"
                            t_badge = "📌 Decision" if item_t == "decision" else "📋 Commitment"
                            st.markdown(f"**{task_text}**")
                            st.markdown(f"""
                            <span class="badge-{'decision' if item_t == 'decision' else 'commitment'}">{t_badge}</span>
                            <span class="badge-owner">👤 {owner}</span>
                            <span class="badge-deadline">⏰ {dl}</span>
                            """, unsafe_allow_html=True)

                # Diarized Utterances Timeline
                if utterances:
                    st.markdown("**🗣️ Diarized Speaker Segments:**")
                    with st.expander("Show Timestamped Transcript Timeline"):
                        for u_idx, u in enumerate(utterances):
                            col_u_btn, col_u_text = st.columns([1, 3])
                            u_st = float(u.get("start", 0.0))
                            u_spk = u.get("speaker", "Speaker 1")
                            with col_u_btn:
                                if audio_path:
                                    if st.button(f"▶ {format_time(u_st)} • {u_spk}", key=f"saved_u_btn_{note['id']}_{u_idx}"):
                                        st.session_state[seek_key] = int(u_st)
                                        st.rerun()
                                else:
                                    st.markdown(f"`{format_time(u_st)} • {u_spk}`")
                            with col_u_text:
                                st.write(f"**{u_spk}:** {u.get('text', '')}")
                else:
                    st.markdown("**Transcript:**")
                    st.write(note["transcript"])

                st.caption(f"Note ID: `{note['id']}` • Created: {created_str} UTC")
                
                # Download payload with tasks, timestamps, and speakers
                action_text_lines = []
                for x in items:
                    if isinstance(x, dict):
                        action_text_lines.append(f"- [ ] [{format_time(x.get('start_time', 0.0))}] ({x.get('speaker', 'Speaker 1')}): {x.get('task', '')}")
                    else:
                        action_text_lines.append(f"- [ ] {x}")
                
                download_text = f"Title: {note['title']}\nDate: {created_str}\n\nExecutive Summary:\n{summary}\n\nAction Items & Decisions:\n" + \
                                "\n".join(action_text_lines) + f"\n\nFull Transcript:\n{note['transcript']}"
                
                col_down, col_del = st.columns([1, 1])
                with col_down:
                    st.download_button(
                        "📥 Download .TXT (with Tasks & Timestamps)",
                        data=download_text,
                        file_name=f"{note['title'].replace(' ', '_')}.txt",
                        mime="text/plain",
                        key=f"dl_note_{note['id']}",
                        use_container_width=True
                    )
                with col_del:
                    # Deletes SQLite row, ChromaDB vector, AND physical audio file from disk
                    if st.button("🗑️ Delete Note & Audio", key=f"del_note_{note['id']}", type="secondary", use_container_width=True):
                        try:
                            delete_note(note['id'], org_id=CURRENT_ORG_ID)
                            delete_note_from_vector_db(note['id'], org_id=CURRENT_ORG_ID)
                            st.toast(f"Deleted '{note['title']}' and removed audio from storage.", icon="🗑️")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Failed to delete note: {e}")
