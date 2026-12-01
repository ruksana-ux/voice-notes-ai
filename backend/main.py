import base64
import os
from contextlib import asynccontextmanager
from typing import List, Optional, Any, Tuple
from uuid import uuid4
from datetime import datetime, timezone
from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from pydantic import BaseModel

from .auth import get_current_tenant
from .database import (
    init_db_async,
    save_note_async,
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
from .config import MAX_AUDIO_SIZE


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
            "Zero-Orphan Audio Storage",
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

    from .config import AUDIO_DIR

    note_id = str(uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    audio_path = ""

    # Persist audio to disk ONLY upon user confirmation (Save)
    if note.audio_base64:
        try:
            raw_bytes = base64.b64decode(note.audio_base64)
            ext = (note.audio_ext or "wav").lstrip(".")
            dest = AUDIO_DIR / f"{note_id}.{ext}"
            with open(dest, "wb") as f:
                f.write(raw_bytes)
            audio_path = str(dest)
        except Exception:
            pass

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
            "commitments_count": len(items_to_save),
            "fulfilled_commitments": fulfilled_ids,
            "alerts_count": len(detected_alerts),
        }

    except Exception as e:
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
