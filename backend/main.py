import asyncio
import base64
import os
import secrets
from contextlib import asynccontextmanager
from typing import List, Optional, Any, Tuple
from uuid import uuid4
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .auth import TenantContext, get_current_tenant, require_org_admin
from .database import (
    init_db_async,
    save_note_async,
    create_pending_note_async,
    update_note_status_async,
    get_note_status_async,
    get_note_by_id_async,
    get_all_notes_async,
    delete_note_async,
    get_commitments_async,
    get_pending_commitments_async,
    update_commitment_status_async,
    save_intelligence_alerts_async,
    get_intelligence_alerts_async,
    update_alert_status_async,
    update_note_speaker_map_async,
    get_commitment_by_id_async,
    update_commitment_verification_async,
    create_share_link_async,
    get_share_link_by_token_async,
    revoke_share_links_for_note_async,
    get_org_settings_async,
    upsert_org_settings_async,
)
from .deepgram_service import transcribe_audio
from .vector_store import (
    add_note_to_vector_db_async,
    semantic_search_async,
    delete_note_from_vector_db_async,
)
from .ai_service import (
    analyze_transcript,
    ask_cross_meeting_memory_async,
    detect_cross_meeting_intelligence,
)
from .config import MAX_AUDIO_SIZE, SYNC_PROCESSING
from .storage_cloudinary import (
    build_audio_public_id,
    delete_audio_object,
    generate_signed_upload_params,
    get_audio_playback_url,
    get_trimmed_audio_url,
    upload_audio_bytes,
)
from .worker import enqueue_meeting_processing, process_meeting_audio


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        await init_db_async()
    except Exception as exc:
        # Allow startup in offline/mocked environments while logging error
        print(f"[startup] Database migration skipped or failed: {exc}")
    yield


app = FastAPI(
    title="Deepgram AI Voice Assistant",
    version="4.0",
    lifespan=lifespan,
)

# Next.js frontend (localhost:3000) and the Streamlit dev UI (8501).
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8501",
        "http://127.0.0.1:8501",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def home():
    return {
        "name": "AI Voice Assistant API",
        "status": "healthy",
        "version": "4.0",
        "features": [
            "Deepgram Nova-3 Diarization & Utterances",
            "Supabase PostgreSQL + pgvector Semantic Search",
            "Clerk B2B Multi-Tenant Auth & RLS Isolation",
            "Cross-Meeting Memory RAG Q&A",
            "Decisions & Commitments Tracking",
            "Cross-Meeting Contradiction & Blocker Intelligence",
            "Cloudinary Signed Direct-to-Cloud Audio Uploads",
            "Upstash Redis + ARQ Async Processing Workers",
            "Zero-Orphan Cloud Audio Storage",
        ],
    }


# 1. Speech-to-Text with Diarization, Utterances & AI Analysis (In-Memory Only)
@app.post("/transcribe")
@app.post("/api/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    allowed_types = [
        "audio/wav",
        "audio/x-wav",
        "audio/webm",
        "audio/mpeg",
        "audio/mp4",
        "audio/ogg",
    ]

    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=415,
            detail="Unsupported audio format.",
        )

    audio_bytes = await file.read()

    if not audio_bytes:
        raise HTTPException(
            status_code=400,
            detail="Audio file is empty.",
        )

    if len(audio_bytes) > MAX_AUDIO_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"Audio file is too large. Maximum supported limit is {MAX_AUDIO_SIZE // (1024 * 1024)}MB.",
        )

    try:
        transcribe_res = transcribe_audio(
            audio_bytes,
            file.content_type,
        )
        transcript = transcribe_res.get("transcript", "")
        dg_summary = transcribe_res.get("deepgram_summary", "")
        utterances = transcribe_res.get("utterances", [])

        if not transcript.strip():
            raise HTTPException(
                status_code=422,
                detail="No speech detected. Please record again.",
            )

        pending_commitments = await get_pending_commitments_async(org_id=org_id)
        analysis = analyze_transcript(
            transcript,
            dg_summary,
            utterances,
            pending_commitments=pending_commitments,
        )

        return {
            "transcript": transcript,
            "summary": analysis.get("summary", ""),
            "action_items": analysis.get("action_items", []),
            "commitments": analysis.get("commitments", []),
            "fulfilled_commitment_ids": analysis.get("fulfilled_commitment_ids", []),
            "utterances": utterances,
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=502,
            detail=f"Transcription failed: {str(e)}",
        )


# 2. Extract action items directly from text
class AnalyzeRequest(BaseModel):
    transcript: str
    utterances: Optional[List[Any]] = []
    created_at: Optional[str] = None


@app.post("/notes/analyze")
@app.post("/api/notes/analyze")
async def analyze_text(
    req: AnalyzeRequest,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    if not req.transcript.strip():
        raise HTTPException(status_code=400, detail="Transcript cannot be empty.")
    pending = await get_pending_commitments_async(org_id=org_id)
    return analyze_transcript(
        req.transcript.strip(),
        utterances=req.utterances,
        pending_commitments=pending,
        created_at=req.created_at,
    )


# 3. Save note with action items, utterances and audio bytes
class NoteRequest(BaseModel):
    title: str
    transcript: str
    summary: Optional[str] = ""
    action_items: Optional[List[Any]] = []
    commitments: Optional[List[Any]] = []
    fulfilled_commitment_ids: Optional[List[str]] = []
    utterances: Optional[List[Any]] = []
    audio_base64: Optional[str] = None
    audio_ext: Optional[str] = "wav"


@app.post("/notes")
@app.post("/api/notes")
async def create_note(
    note: NoteRequest,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, user_id = tenant
    if not note.title.strip() or not note.transcript.strip():
        raise HTTPException(
            status_code=400,
            detail="Title and transcript cannot be empty.",
        )

    note_id = str(uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    audio_path = ""
    audio_public_id = ""

    # Backward-compatible server-side upload: Cloudinary first, local disk fallback.
    if note.audio_base64:
        try:
            raw_bytes = base64.b64decode(note.audio_base64)
            ext = (note.audio_ext or "wav").lstrip(".")
            audio_public_id, playback = await asyncio.to_thread(
                upload_audio_bytes, raw_bytes, org_id, note_id, ext
            )
            if playback and not playback.startswith("http"):
                audio_path = playback
        except Exception:
            audio_path = ""

    items_to_save = note.commitments or note.action_items or []
    fulfilled_ids = list(note.fulfilled_commitment_ids or [])

    if not items_to_save:
        pending = await get_pending_commitments_async(org_id=org_id)
        analysis = analyze_transcript(
            note.transcript.strip(),
            utterances=note.utterances,
            pending_commitments=pending,
            created_at=created_at,
        )
        items_to_save = analysis.get("commitments", [])
        if not note.summary:
            note.summary = analysis.get("summary", "")
        fulfilled_ids.extend(analysis.get("fulfilled_commitment_ids", []))

    for cid in fulfilled_ids:
        await update_commitment_status_async(cid, "fulfilled", org_id=org_id)

    try:
        await save_note_async(
            note_id,
            note.title.strip(),
            note.transcript.strip(),
            created_at,
            summary=note.summary.strip() if note.summary else "",
            action_items=items_to_save,
            audio_path=audio_path,
            utterances=note.utterances or [],
            org_id=org_id,
            user_id=user_id,
            audio_public_id=audio_public_id,
            status="ready",
        )

        await add_note_to_vector_db_async(
            note_id,
            note.title.strip(),
            note.transcript.strip(),
            created_at,
            summary=note.summary.strip() if note.summary else "",
            utterances=note.utterances or [],
            org_id=org_id,
            user_id=user_id,
        )

        detected_alerts = []
        try:
            all_org_commitments = await get_commitments_async(org_id=org_id)
            historical_commitments = [c for c in all_org_commitments if c.get("note_id") != note_id]
            detected_alerts = detect_cross_meeting_intelligence(
                new_note_id=note_id,
                new_note_title=note.title.strip(),
                new_transcript=note.transcript.strip(),
                new_utterances=note.utterances or [],
                new_commitments=items_to_save,
                historical_commitments=historical_commitments,
            )
            if detected_alerts:
                await save_intelligence_alerts_async(detected_alerts, org_id=org_id, user_id=user_id)
        except Exception:
            pass

        return {
            "message": "Note saved successfully",
            "note_id": note_id,
            "org_id": org_id,
            "user_id": user_id,
            "audio_path": audio_path,
            "audio_public_id": audio_public_id,
            "audio_url": get_audio_playback_url(audio_public_id or audio_path, org_id=org_id),
            "status": "ready",
            "commitments_count": len(items_to_save),
            "fulfilled_commitments": fulfilled_ids,
            "alerts_count": len(detected_alerts),
        }

    except Exception as e:
        if audio_public_id:
            try:
                await asyncio.to_thread(delete_audio_object, audio_public_id)
            except Exception:
                pass
        if audio_path and os.path.exists(audio_path):
            try:
                os.remove(audio_path)
            except Exception:
                pass
        raise HTTPException(
            status_code=500,
            detail=f"Could not save or index note: {str(e)}",
        )


# 4. Display saved notes (strictly scoped to org_id)
@app.get("/notes")
@app.get("/api/notes")
async def list_notes(tenant: Tuple[str, str] = Depends(get_current_tenant)):
    org_id, _user_id = tenant
    return await get_all_notes_async(org_id=org_id)


# 4b. Signed direct-to-cloud audio upload (Cloudinary)
class SignedUploadRequest(BaseModel):
    title: Optional[str] = "Untitled Recording"


@app.post("/audio/signed-upload")
@app.post("/api/audio/signed-upload")
async def signed_audio_upload(
    req: Optional[SignedUploadRequest] = None,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    """
    Creates a pending note and returns Cloudinary signed upload parameters so the
    client can upload audio directly to Cloudinary without routing it through FastAPI.
    """
    org_id, user_id = tenant
    note_id = str(uuid4())
    title = (req.title if req and req.title else "Untitled Recording").strip() or "Untitled Recording"

    await create_pending_note_async(
        note_id=note_id,
        org_id=org_id,
        user_id=user_id,
        title=title,
        status="uploading",
        audio_public_id="",
        audio_path="",
    )

    params = generate_signed_upload_params(org_id, note_id)
    return {
        **params,
        "note_id": note_id,
        "org_id": org_id,
        "status": "uploading",
        "audio_public_id": params.get("effective_public_id") or build_audio_public_id(org_id, note_id),
    }


# 4c. Non-blocking ARQ processing enqueue (202 Accepted)
class ProcessAudioRequest(BaseModel):
    note_id: str
    audio_public_id: Optional[str] = None
    audio_url: Optional[str] = None
    title: Optional[str] = None


@app.post("/audio/process")
@app.post("/api/audio/process")
async def process_audio(
    req: ProcessAudioRequest,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    """Enqueues the heavy transcription/AI/vector pipeline and returns immediately."""
    org_id, user_id = tenant
    note_id = str(req.note_id)

    note = await get_note_status_async(note_id, org_id=org_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")

    title = (req.title or note.get("title") or "Untitled Recording").strip() or "Untitled Recording"
    public_id = (req.audio_public_id or note.get("audio_public_id") or note_id).strip()
    if not public_id.startswith("vocalis/"):
        public_id = build_audio_public_id(org_id, public_id)
    audio_url = (req.audio_url or "").strip() or get_audio_playback_url(public_id, org_id=org_id)

    await update_note_status_async(
        note_id,
        org_id=org_id,
        status="processing",
        error_message="",
        title=title,
        audio_public_id=public_id,
        audio_path="",
    )

    if SYNC_PROCESSING:
        try:
            result = await process_meeting_audio(
                {}, note_id, org_id, user_id, public_id, audio_url
            )
            return JSONResponse(
                status_code=202,
                content={
                    "note_id": note_id,
                    "status": result.get("status", "ready"),
                    "org_id": org_id,
                    "mode": "sync",
                },
            )
        except Exception as exc:
            return JSONResponse(
                status_code=202,
                content={
                    "note_id": note_id,
                    "status": "failed",
                    "org_id": org_id,
                    "error": str(exc)[:500],
                    "mode": "sync",
                },
            )

    try:
        await enqueue_meeting_processing(note_id, org_id, user_id, public_id, audio_url)
    except Exception as exc:
        # If Redis is temporarily unavailable, process inline rather than losing the note.
        try:
            result = await process_meeting_audio(
                {}, note_id, org_id, user_id, public_id, audio_url
            )
            return JSONResponse(
                status_code=202,
                content={
                    "note_id": note_id,
                    "status": result.get("status", "ready"),
                    "org_id": org_id,
                    "mode": "inline_fallback",
                },
            )
        except Exception:
            await update_note_status_async(
                note_id,
                org_id=org_id,
                status="failed",
                error_message=f"Queue unavailable: {exc}",
                audio_public_id=public_id,
            )
            raise HTTPException(status_code=503, detail="Audio processing queue is unavailable.")

    return JSONResponse(
        status_code=202,
        content={
            "note_id": note_id,
            "status": "processing",
            "org_id": org_id,
            "mode": "async",
        },
    )


# 4d. Calendar / meeting-bot audio URL ingestion (202 Accepted)
class IngestMeetingUrlRequest(BaseModel):
    meeting_url: str
    title: Optional[str] = None
    calendar_event_id: Optional[str] = None


@app.post("/meetings/ingest-url")
@app.post("/api/meetings/ingest-url")
async def ingest_meeting_url(
    req: IngestMeetingUrlRequest,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    """
    Accepts a pre-recorded meeting audio URL from a calendar integration or
    meeting bot, creates a tenant-scoped pending note, and enqueues the same
    processing pipeline used by uploaded audio.
    """
    org_id, user_id = tenant
    meeting_url = (req.meeting_url or "").strip()
    if not (meeting_url.startswith("http://") or meeting_url.startswith("https://")):
        raise HTTPException(
            status_code=400,
            detail="meeting_url must start with http:// or https://.",
        )

    note_id = str(uuid4())
    title = (req.title or "Calendar Meeting").strip() or "Calendar Meeting"

    await create_pending_note_async(
        note_id=note_id,
        org_id=org_id,
        user_id=user_id,
        title=title,
        status="processing",
        audio_public_id="",
        audio_path="",
    )

    # External audio lives behind meeting_url; there is no Cloudinary public id.
    if SYNC_PROCESSING:
        try:
            result = await process_meeting_audio(
                {}, note_id, org_id, user_id, "", meeting_url
            )
            return JSONResponse(
                status_code=202,
                content={
                    "note_id": note_id,
                    "status": result.get("status", "ready"),
                    "org_id": org_id,
                    "mode": "sync",
                },
            )
        except Exception as exc:
            return JSONResponse(
                status_code=202,
                content={
                    "note_id": note_id,
                    "status": "failed",
                    "org_id": org_id,
                    "error": str(exc)[:500],
                    "mode": "sync",
                },
            )

    try:
        await enqueue_meeting_processing(note_id, org_id, user_id, "", meeting_url)
    except Exception as exc:
        # If Redis is temporarily unavailable, process inline rather than losing the note.
        try:
            result = await process_meeting_audio(
                {}, note_id, org_id, user_id, "", meeting_url
            )
            return JSONResponse(
                status_code=202,
                content={
                    "note_id": note_id,
                    "status": result.get("status", "ready"),
                    "org_id": org_id,
                    "mode": "inline_fallback",
                },
            )
        except Exception:
            await update_note_status_async(
                note_id,
                org_id=org_id,
                status="failed",
                error_message=f"Queue unavailable: {exc}",
                audio_public_id="",
            )
            raise HTTPException(status_code=503, detail="Audio processing queue is unavailable.")

    return JSONResponse(
        status_code=202,
        content={
            "note_id": note_id,
            "status": "processing",
            "org_id": org_id,
            "mode": "async",
            "calendar_event_id": req.calendar_event_id,
        },
    )


@app.get("/notes/{note_id}/status")
@app.get("/api/notes/{note_id}/status")
async def note_processing_status(
    note_id: str,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    row = await get_note_status_async(note_id, org_id=org_id)
    if not row:
        raise HTTPException(status_code=404, detail="Note not found.")
    return {
        "note_id": row.get("id"),
        "org_id": row.get("org_id"),
        "title": row.get("title"),
        "status": row.get("status") or "ready",
        "error_message": row.get("error_message") or "",
        "audio_public_id": row.get("audio_public_id") or "",
        "audio_url": get_audio_playback_url(
            row.get("audio_public_id") or row.get("audio_path"), org_id=org_id
        ),
        "created_at": row.get("created_at"),
    }


@app.get("/notes/{note_id}")
@app.get("/api/notes/{note_id}")
async def get_voice_note(
    note_id: str,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    note = await get_note_by_id_async(note_id, org_id=org_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")
    return note


# 5. AI semantic search (strictly scoped to org_id)
@app.get("/search")
@app.get("/api/search")
async def search_voice_notes(
    query: str,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    if not query.strip():
        raise HTTPException(
            status_code=400,
            detail="Please enter a search query.",
        )

    return await semantic_search_async(query, org_id=org_id)


# 6. Delete a note (Zero-Orphan Storage strictly scoped to org_id)
@app.delete("/notes/{note_id}")
@app.delete("/api/notes/{note_id}")
async def delete_voice_note(
    note_id: str,
    context: TenantContext = Depends(require_org_admin),
):
    org_id = context.org_id
    deleted = await delete_note_async(note_id, org_id=org_id)
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail="Note not found.",
        )

    await delete_note_from_vector_db_async(note_id, org_id=org_id)

    return {
        "message": "Note and associated audio file deleted successfully",
        "note_id": note_id,
    }


# 7. Commitments and Decisions Management
@app.get("/commitments")
@app.get("/api/commitments")
async def list_commitments(
    status: Optional[str] = None,
    owner: Optional[str] = None,
    item_type: Optional[str] = None,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    return await get_commitments_async(status=status, owner=owner, item_type=item_type, org_id=org_id)


class CommitmentUpdateRequest(BaseModel):
    status: Optional[str] = None


@app.patch("/commitments/{commitment_id}")
@app.patch("/api/commitments/{commitment_id}")
async def patch_commitment(
    commitment_id: str,
    req: Optional[CommitmentUpdateRequest] = None,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    new_status = req.status if req and req.status else None
    if not new_status:
        current_rows = await get_commitments_async(org_id=org_id)
        curr = next((c for c in current_rows if c["id"] == commitment_id), None)
        if not curr:
            raise HTTPException(status_code=404, detail="Commitment not found.")
        new_status = "fulfilled" if curr.get("status") == "pending" else "pending"

    updated = await update_commitment_status_async(commitment_id, new_status, org_id=org_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Commitment not found.")

    return {
        "message": "Commitment status updated successfully",
        "id": commitment_id,
        "status": new_status.lower(),
    }


# 8. Cross-Meeting Conversational Memory RAG Q&A with Clickable Timestamp Citations
class MemoryAskRequest(BaseModel):
    question: str
    top_k: Optional[int] = 6


@app.post("/memory/ask")
@app.post("/api/memory/ask")
async def memory_ask(
    req: MemoryAskRequest,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    if not req.question or not req.question.strip():
        raise HTTPException(
            status_code=400,
            detail="Question cannot be empty.",
        )

    try:
        return await ask_cross_meeting_memory_async(
            question=req.question.strip(),
            top_k=req.top_k or 6,
            org_id=org_id,
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Cross-meeting memory query failed: {str(e)}",
        )


# 9. Cross-Meeting Intelligence Alerts (Contradictions, Decision Reversals & Recurring Blockers)
@app.get("/intelligence/alerts")
@app.get("/api/intelligence/alerts")
async def list_intelligence_alerts(
    status: Optional[str] = None,
    alert_type: Optional[str] = None,
    note_id: Optional[str] = None,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    return await get_intelligence_alerts_async(
        status=status, alert_type=alert_type, note_id=note_id, org_id=org_id
    )


class AlertUpdateRequest(BaseModel):
    status: Optional[str] = "resolved"


@app.patch("/intelligence/alerts/{alert_id}")
@app.patch("/api/intelligence/alerts/{alert_id}")
async def patch_intelligence_alert(
    alert_id: str,
    req: Optional[AlertUpdateRequest] = None,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
    new_status = req.status if req and req.status else "resolved"
    updated = await update_alert_status_async(alert_id, new_status, org_id=org_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Intelligence alert not found.")
    return {
        "message": "Intelligence alert updated successfully",
        "id": alert_id,
        "status": new_status.lower(),
    }


# ---------------------------------------------------------------------------
# Phase 3A: Speaker resolution, verification, B2B2C sharing & privacy settings
# ---------------------------------------------------------------------------

def _parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class SpeakerMapRequest(BaseModel):
    speaker_map: dict[str, str]


@app.patch("/notes/{note_id}/speakers")
@app.patch("/api/notes/{note_id}/speakers")
async def update_note_speakers(
    note_id: str,
    req: SpeakerMapRequest,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    """Stores human-readable speaker names (e.g. Speaker 1 -> Alice) for a note."""
    org_id, _user_id = tenant
    note = await get_note_by_id_async(note_id, org_id=org_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")

    clean_map = {
        str(label).strip(): str(name).strip()
        for label, name in (req.speaker_map or {}).items()
        if str(label).strip() and str(name).strip()
    }
    updated = await update_note_speaker_map_async(note_id, clean_map, org_id=org_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Note not found.")

    return {
        "message": "Speaker map updated successfully",
        "note_id": note_id,
        "speaker_map": clean_map,
    }


class CommitmentVerifyRequest(BaseModel):
    verified: Optional[bool] = None


@app.patch("/commitments/{commitment_id}/verify")
@app.patch("/api/commitments/{commitment_id}/verify")
async def verify_commitment(
    commitment_id: str,
    req: Optional[CommitmentVerifyRequest] = None,
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    """Toggles the human verification stamp on a commitment/decision."""
    org_id, user_id = tenant
    current = await get_commitment_by_id_async(commitment_id, org_id=org_id)
    if not current:
        current = next(
            (c for c in await get_commitments_async(org_id=org_id) if c.get("id") == commitment_id),
            None,
        )
    if not current:
        raise HTTPException(status_code=404, detail="Commitment not found.")

    if req is not None and req.verified is not None:
        new_verified = bool(req.verified)
    else:
        new_verified = not bool(current.get("verified"))

    verified_by = user_id if new_verified else None
    updated = await update_commitment_verification_async(
        commitment_id,
        new_verified,
        verified_by=verified_by,
        org_id=org_id,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Commitment not found.")

    return {
        "message": "Commitment verification updated successfully",
        "id": commitment_id,
        "verified": new_verified,
        "verified_by": verified_by,
    }


class ShareLinkRequest(BaseModel):
    hide_transcript: bool = False
    expires_at: Optional[str] = None
    expires_in_days: Optional[int] = None


@app.post("/notes/{note_id}/share")
@app.post("/api/notes/{note_id}/share")
async def create_note_share_link(
    note_id: str,
    req: Optional[ShareLinkRequest] = None,
    context: TenantContext = Depends(require_org_admin),
):
    """Creates a B2B2C client share token for a note (admin only)."""
    org_id = context.org_id
    note = await get_note_by_id_async(note_id, org_id=org_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")

    hide_transcript = bool(req.hide_transcript) if req else False
    expires_at: Optional[datetime] = None
    if req and req.expires_at:
        try:
            expires_at = _parse_iso_datetime(req.expires_at)
        except ValueError:
            raise HTTPException(status_code=400, detail="expires_at must be an ISO-8601 timestamp.")
    elif req and req.expires_in_days is not None:
        if req.expires_in_days < 0:
            raise HTTPException(status_code=400, detail="expires_in_days cannot be negative.")
        expires_at = datetime.now(timezone.utc) + timedelta(days=req.expires_in_days)

    token = secrets.token_urlsafe(32)
    link = await create_share_link_async(
        note_id=note_id,
        org_id=org_id,
        token=token,
        hide_transcript=hide_transcript,
        expires_at=expires_at,
    )

    return {
        "message": "Share link created successfully",
        "note_id": note_id,
        "token": token,
        "share_url": f"/api/public/share/{token}",
        "hide_transcript": hide_transcript,
        "expires_at": link.get("expires_at"),
        "created_at": link.get("created_at"),
    }


@app.delete("/notes/{note_id}/share")
@app.delete("/api/notes/{note_id}/share")
async def revoke_note_share_link(
    note_id: str,
    context: TenantContext = Depends(require_org_admin),
):
    """Revokes every active public share token for a note (admin only)."""
    org_id = context.org_id
    note = await get_note_by_id_async(note_id, org_id=org_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")

    revoked = await revoke_share_links_for_note_async(note_id, org_id=org_id)
    return {
        "message": "Share links revoked successfully",
        "note_id": note_id,
        "revoked": revoked,
    }


def _apply_speaker_resolution(item: dict, speaker_map: dict) -> dict:
    resolved = dict(item)
    label = str(resolved.get("speaker") or resolved.get("speaker_id") or "")
    resolved["speaker_name"] = speaker_map.get(label, label or "Unknown speaker")
    return resolved


@app.get("/public/share/{token}")
@app.get("/api/public/share/{token}")
async def get_public_shared_note(token: str):
    """
    Unauthenticated, read-only B2B2C share view.

    Returns only verified decisions, contradiction alerts, resolved speaker names
    and audio proof. When `hide_transcript` is set, the full recording URL/id is
    never exposed: only trimmed Cloudinary clips for verified decisions are returned.
    """
    link = await get_share_link_by_token_async(token)
    if not link:
        raise HTTPException(status_code=404, detail="Share link not found.")
    if link.get("revoked"):
        raise HTTPException(status_code=410, detail="Share link has been revoked.")

    expires_at = link.get("expires_at")
    if expires_at:
        try:
            expiry = _parse_iso_datetime(str(expires_at))
        except ValueError:
            expiry = None
        if expiry is not None and expiry <= datetime.now(timezone.utc):
            raise HTTPException(status_code=410, detail="Share link has expired.")

    note_id = str(link.get("note_id"))
    org_id = str(link.get("org_id"))
    note = await get_note_by_id_async(note_id, org_id=org_id)
    if not note:
        raise HTTPException(status_code=404, detail="Shared note not found.")

    speaker_map = note.get("speaker_map") or {}
    if not isinstance(speaker_map, dict):
        speaker_map = {}

    commitments = await get_commitments_async(note_id=note_id, org_id=org_id)
    verified_items = [c for c in commitments if bool(c.get("verified"))]
    decisions = [_apply_speaker_resolution(c, speaker_map) for c in verified_items]

    alerts = await get_intelligence_alerts_async(note_id=note_id, org_id=org_id)
    public_alerts = []
    for alert in alerts:
        if str(alert.get("status") or "active").lower() == "resolved":
            continue
        enriched = dict(alert)
        enriched["old_speaker_name"] = speaker_map.get(
            str(alert.get("old_speaker") or ""), alert.get("old_speaker")
        )
        enriched["new_speaker_name"] = speaker_map.get(
            str(alert.get("new_speaker") or ""), alert.get("new_speaker")
        )
        public_alerts.append(enriched)

    hide_transcript = bool(link.get("hide_transcript"))
    audio_public_id = str(note.get("audio_public_id") or note.get("audio_path") or "")

    audio: dict[str, Any] = {"hide_transcript": hide_transcript}
    if hide_transcript:
        clips = []
        for decision in verified_items:
            start = decision.get("start_time")
            if start is None:
                continue
            end = decision.get("end_time")
            if end is None:
                end = float(start) + 10.0
            clip_url = get_trimmed_audio_url(
                audio_public_id, start, end, org_id=org_id
            )
            if not clip_url:
                continue
            clips.append(
                {
                    "commitment_id": decision.get("id"),
                    "start_time": float(start),
                    "end_time": float(end),
                    "url": clip_url,
                }
            )
        audio["clips"] = clips
    else:
        audio["audio_public_id"] = audio_public_id
        audio["audio_url"] = get_audio_playback_url(audio_public_id, org_id=org_id)

    response: dict[str, Any] = {
        "note_id": note.get("id"),
        "title": note.get("title"),
        "created_at": note.get("created_at"),
        "hide_transcript": hide_transcript,
        "speaker_map": speaker_map,
        "decisions": decisions,
        "alerts": public_alerts,
        "audio": audio,
    }
    if not hide_transcript:
        response["transcript"] = note.get("transcript") or ""
    return response


class OrgSettingsRequest(BaseModel):
    retention_days: Optional[int] = None
    zero_data_retention: Optional[bool] = None
    slack_webhook_url: Optional[str] = None
    custom_webhook_url: Optional[str] = None


def _validate_webhook_url(value: Optional[str], field_name: str) -> None:
    if value is None:
        return
    candidate = value.strip()
    if candidate and not (
        candidate.startswith("http://") or candidate.startswith("https://")
    ):
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} must start with http:// or https://.",
        )


@app.get("/org/settings")
@app.get("/api/org/settings")
async def read_org_settings(
    context: TenantContext = Depends(require_org_admin),
):
    """Returns the organization's retention, privacy and webhook settings."""
    return await get_org_settings_async(org_id=context.org_id)


@app.put("/org/settings")
@app.put("/api/org/settings")
async def write_org_settings(
    req: OrgSettingsRequest,
    context: TenantContext = Depends(require_org_admin),
):
    """Updates retention, privacy and webhook destinations (admin only)."""
    if req.retention_days is not None and req.retention_days < 1:
        raise HTTPException(status_code=400, detail="retention_days must be at least 1.")
    _validate_webhook_url(req.slack_webhook_url, "slack_webhook_url")
    _validate_webhook_url(req.custom_webhook_url, "custom_webhook_url")
    return await upsert_org_settings_async(
        org_id=context.org_id,
        retention_days=req.retention_days,
        zero_data_retention=req.zero_data_retention,
        slack_webhook_url=req.slack_webhook_url,
        custom_webhook_url=req.custom_webhook_url,
    )
