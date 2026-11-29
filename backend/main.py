import base64
import os
from contextlib import asynccontextmanager
from typing import List, Optional, Any
from uuid import uuid4
from datetime import datetime, timezone
from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel

from .database import (
    init_db, save_note, get_all_notes, delete_note, get_note_by_id,
    get_commitments, get_pending_commitments, update_commitment_status,
    save_intelligence_alerts, get_intelligence_alerts, update_alert_status
)
from .deepgram_service import transcribe_audio
from .vector_store import add_note_to_vector_db, semantic_search, delete_note_from_vector_db
from .ai_service import analyze_transcript, ask_cross_meeting_memory, detect_cross_meeting_intelligence
from .config import MAX_AUDIO_SIZE, AUDIO_DIR


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Deepgram AI Voice Assistant",
    version="3.0",
    lifespan=lifespan
)

# Ensure database tables exist immediately upon import
init_db()


@app.get("/")
def home():
    return {
        "name": "AI Voice Assistant API",
        "status": "healthy",
        "version": "3.0",
        "features": [
            "Deepgram Nova-3 Diarization & Utterances",
            "ChromaDB Semantic Vector Search",
            "Cross-Meeting Memory RAG Q&A",
            "Decisions & Commitments Tracking",
            "Cross-Meeting Contradiction & Blocker Intelligence",
            "Zero-Orphan Audio Storage"
        ]
    }


# 1. Speech-to-Text with Diarization, Utterances & AI Analysis (In-Memory Only)
@app.post("/transcribe")
@app.post("/api/transcribe")
async def transcribe(file: UploadFile = File(...)):
    allowed_types = [
        "audio/wav",
        "audio/x-wav",
        "audio/webm",
        "audio/mpeg",
        "audio/mp4",
        "audio/ogg"
    ]

    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=415,
            detail="Unsupported audio format."
        )

    audio_bytes = await file.read()

    if not audio_bytes:
        raise HTTPException(
            status_code=400,
            detail="Audio file is empty."
        )

    if len(audio_bytes) > MAX_AUDIO_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"Audio file is too large. Maximum supported limit is {MAX_AUDIO_SIZE // (1024 * 1024)}MB."
        )

    try:
        # Transcribe with diarize=true and utterances=true (never saved to disk here)
        transcribe_res = transcribe_audio(
            audio_bytes,
            file.content_type
        )
        transcript = transcribe_res.get("transcript", "")
        dg_summary = transcribe_res.get("deepgram_summary", "")
        utterances = transcribe_res.get("utterances", [])

        if not transcript.strip():
            raise HTTPException(
                status_code=422,
                detail="No speech detected. Please record again."
            )

        # AI Action Item & Summary Extraction with timestamp linking & prior commitments
        pending_commitments = get_pending_commitments()
        analysis = analyze_transcript(
            transcript,
            dg_summary,
            utterances,
            pending_commitments=pending_commitments
        )

        return {
            "transcript": transcript,
            "summary": analysis.get("summary", ""),
            "action_items": analysis.get("action_items", []),
            "commitments": analysis.get("commitments", []),
            "fulfilled_commitment_ids": analysis.get("fulfilled_commitment_ids", []),
            "utterances": utterances
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=502,
            detail=f"Transcription failed: {str(e)}"
        )


# 2. Extract action items directly from text
class AnalyzeRequest(BaseModel):
    transcript: str
    utterances: Optional[List[Any]] = []
    created_at: Optional[str] = None


@app.post("/notes/analyze")
@app.post("/api/notes/analyze")
def analyze_text(req: AnalyzeRequest):
    if not req.transcript.strip():
        raise HTTPException(status_code=400, detail="Transcript cannot be empty.")
    pending = get_pending_commitments()
    return analyze_transcript(
        req.transcript.strip(),
        utterances=req.utterances,
        pending_commitments=pending,
        created_at=req.created_at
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
def create_note(note: NoteRequest):
    if not note.title.strip() or not note.transcript.strip():
        raise HTTPException(
            status_code=400,
            detail="Title and transcript cannot be empty."
        )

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
        except Exception as e:
            # Continue even if audio save fails
            pass

    # Extract commitments or use provided
    items_to_save = note.commitments or note.action_items or []
    fulfilled_ids = list(note.fulfilled_commitment_ids or [])

    # If no commitments passed explicitly, extract them automatically
    if not items_to_save:
        pending = get_pending_commitments()
        analysis = analyze_transcript(
            note.transcript.strip(),
            utterances=note.utterances,
            pending_commitments=pending,
            created_at=created_at
        )
        items_to_save = analysis.get("commitments", [])
        if not note.summary:
            note.summary = analysis.get("summary", "")
        fulfilled_ids.extend(analysis.get("fulfilled_commitment_ids", []))

    # Auto-fulfill prior commitments confirmed in this meeting
    for cid in fulfilled_ids:
        update_commitment_status(cid, "fulfilled")

    try:
        save_note(
            note_id,
            note.title.strip(),
            note.transcript.strip(),
            created_at,
            summary=note.summary.strip() if note.summary else "",
            action_items=items_to_save,
            audio_path=audio_path,
            utterances=note.utterances or []
        )

        add_note_to_vector_db(
            note_id,
            note.title.strip(),
            note.transcript.strip(),
            created_at,
            summary=note.summary.strip() if note.summary else "",
            utterances=note.utterances or []
        )

        # Cross-Meeting Intelligence: detect contradictions, reversals, and recurring blockers
        detected_alerts = []
        try:
            historical_commitments = [c for c in get_commitments() if c.get("note_id") != note_id]
            detected_alerts = detect_cross_meeting_intelligence(
                new_note_id=note_id,
                new_note_title=note.title.strip(),
                new_transcript=note.transcript.strip(),
                new_utterances=note.utterances or [],
                new_commitments=items_to_save,
                historical_commitments=historical_commitments
            )
            if detected_alerts:
                save_intelligence_alerts(detected_alerts)
        except Exception:
            pass

        return {
            "message": "Note saved successfully",
            "note_id": note_id,
            "audio_path": audio_path,
            "commitments_count": len(items_to_save),
            "fulfilled_commitments": fulfilled_ids,
            "alerts_count": len(detected_alerts)
        }

    except Exception as e:
        # Cleanup audio file if database save failed
        if audio_path and os.path.exists(audio_path):
            try:
                os.remove(audio_path)
            except Exception:
                pass
        raise HTTPException(
            status_code=500,
            detail=f"Could not save or index note: {str(e)}"
        )


# 4. Display saved notes
@app.get("/notes")
@app.get("/api/notes")
def list_notes():
    return get_all_notes()


# 5. AI semantic search
@app.get("/search")
@app.get("/api/search")
def search_voice_notes(query: str):
    if not query.strip():
        raise HTTPException(
            status_code=400,
            detail="Please enter a search query."
        )

    return semantic_search(query)


# 6. Delete a note (Deletes SQLite row, ChromaDB vector, commitments, and physical audio file)
@app.delete("/notes/{note_id}")
@app.delete("/api/notes/{note_id}")
def delete_voice_note(note_id: str):
    deleted = delete_note(note_id)
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail="Note not found."
        )

    delete_note_from_vector_db(note_id)

    return {
        "message": "Note and associated audio file deleted successfully",
        "note_id": note_id
    }


# 7. Commitments and Decisions Management
@app.get("/commitments")
@app.get("/api/commitments")
def list_commitments(status: Optional[str] = None, owner: Optional[str] = None, item_type: Optional[str] = None):
    return get_commitments(status=status, owner=owner, item_type=item_type)


class CommitmentUpdateRequest(BaseModel):
    status: Optional[str] = None


@app.patch("/commitments/{commitment_id}")
@app.patch("/api/commitments/{commitment_id}")
def patch_commitment(commitment_id: str, req: Optional[CommitmentUpdateRequest] = None):
    new_status = req.status if req and req.status else None
    if not new_status:
        # Toggle current status
        current_rows = get_commitments()
        curr = next((c for c in current_rows if c["id"] == commitment_id), None)
        if not curr:
            raise HTTPException(status_code=404, detail="Commitment not found.")
        new_status = "fulfilled" if curr.get("status") == "pending" else "pending"

    updated = update_commitment_status(commitment_id, new_status)
    if not updated:
        raise HTTPException(status_code=404, detail="Commitment not found.")

    return {
        "message": "Commitment status updated successfully",
        "id": commitment_id,
        "status": new_status.lower()
    }


# 8. Cross-Meeting Conversational Memory RAG Q&A with Clickable Timestamp Citations
class MemoryAskRequest(BaseModel):
    question: str
    top_k: Optional[int] = 6


@app.post("/memory/ask")
@app.post("/api/memory/ask")
def memory_ask(req: MemoryAskRequest):
    if not req.question or not req.question.strip():
        raise HTTPException(
            status_code=400,
            detail="Question cannot be empty."
        )

    try:
        return ask_cross_meeting_memory(
            question=req.question.strip(),
            top_k=req.top_k or 6
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Cross-meeting memory query failed: {str(e)}"
        )


# 9. Cross-Meeting Intelligence Alerts (Contradictions, Decision Reversals & Recurring Blockers)
@app.get("/intelligence/alerts")
@app.get("/api/intelligence/alerts")
def list_intelligence_alerts(
    status: Optional[str] = None,
    alert_type: Optional[str] = None,
    note_id: Optional[str] = None
):
    return get_intelligence_alerts(status=status, alert_type=alert_type, note_id=note_id)


class AlertUpdateRequest(BaseModel):
    status: Optional[str] = "resolved"


@app.patch("/intelligence/alerts/{alert_id}")
@app.patch("/api/intelligence/alerts/{alert_id}")
def patch_intelligence_alert(alert_id: str, req: Optional[AlertUpdateRequest] = None):
    new_status = req.status if req and req.status else "resolved"
    updated = update_alert_status(alert_id, new_status)
    if not updated:
        raise HTTPException(status_code=404, detail="Intelligence alert not found.")
    return {
        "message": "Intelligence alert updated successfully",
        "id": alert_id,
        "status": new_status.lower()
    }
