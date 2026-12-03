import asyncio
import base64
import os
from contextlib import asynccontextmanager
from typing import List, Optional, Any, Tuple
from uuid import uuid4
from datetime import datetime, timezone
from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .auth import get_current_tenant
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
    tenant: Tuple[str, str] = Depends(get_current_tenant),
):
    org_id, _user_id = tenant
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
