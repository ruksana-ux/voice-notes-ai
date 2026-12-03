"""
ARQ background worker for the heavy voice-note pipeline.

Pipeline steps executed outside the FastAPI request lifecycle:
1. Download the audio asset from Cloudinary.
2. Run Deepgram Nova-3 diarization/utterance transcription.
3. Run LLM/NLP decision and commitment extraction.
4. Upsert note + utterance embeddings into Supabase pgvector.
5. Run cross-meeting contradiction/blocker detection.
6. Mark the note row `ready` (or `failed` with `error_message`).

Run with:
    arq backend.worker.WorkerSettings
"""

import asyncio
from typing import Any, Dict, Optional, Tuple

import httpx
from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

try:
    from .ai_service import analyze_transcript, detect_cross_meeting_intelligence
    from .config import get_upstash_redis_url
    from .database import (
        get_commitments_async,
        get_note_status_async,
        get_pending_commitments_async,
        init_db_async,
        save_intelligence_alerts_async,
        save_note_async,
        update_commitment_status_async,
        update_note_status_async,
    )
    from .deepgram_service import transcribe_audio
    from .storage_cloudinary import get_audio_playback_url
    from .vector_store import add_note_to_vector_db_async
except (ImportError, ValueError):
    from backend.ai_service import analyze_transcript, detect_cross_meeting_intelligence
    from backend.config import get_upstash_redis_url
    from backend.database import (
        get_commitments_async,
        get_note_status_async,
        get_pending_commitments_async,
        init_db_async,
        save_intelligence_alerts_async,
        save_note_async,
        update_commitment_status_async,
        update_note_status_async,
    )
    from backend.deepgram_service import transcribe_audio
    from backend.storage_cloudinary import get_audio_playback_url
    from backend.vector_store import add_note_to_vector_db_async


def get_redis_settings() -> RedisSettings:
    """Builds ARQ Redis settings from Upstash, including TLS for rediss://."""
    dsn = get_upstash_redis_url()
    if not dsn:
        raise RuntimeError("UPSTASH_REDIS_URL is not configured.")
    settings = RedisSettings.from_dsn(dsn)
    if settings.ssl:
        # Upstash uses a managed certificate chain; disabling strict verification
        # avoids platform-specific CA bundle failures in serverless runtimes.
        settings.ssl_cert_reqs = None  # type: ignore[assignment]
        settings.ssl_check_hostname = False
    settings.conn_timeout = 15
    settings.conn_retries = 3
    return settings


async def enqueue_meeting_processing(
    note_id: str,
    org_id: str,
    user_id: str,
    audio_public_id: str,
    audio_url: str,
) -> bool:
    """Enqueues a tenant-scoped meeting processing job in Upstash Redis."""
    pool: ArqRedis = await create_pool(get_redis_settings())
    try:
        job = await pool.enqueue_job(
            "process_meeting_audio",
            str(note_id),
            str(org_id),
            str(user_id),
            str(audio_public_id or ""),
            str(audio_url or ""),
            _job_id=f"meeting:{note_id}",
        )
        return job is not None
    finally:
        await pool.aclose()


async def _fetch_audio_bytes(
    audio_url: str,
    audio_public_id: str,
    org_id: str,
) -> Tuple[bytes, str]:
    """Downloads the Cloudinary asset (or reads a legacy local file)."""
    resolved_url = (audio_url or "").strip()
    if not resolved_url:
        resolved_url = get_audio_playback_url(audio_public_id, org_id=org_id)

    if resolved_url.startswith("http://") or resolved_url.startswith("https://"):
        async with httpx.AsyncClient(follow_redirects=True, timeout=300.0) as client:
            response = await client.get(resolved_url)
            response.raise_for_status()
            content_type = response.headers.get("content-type", "audio/wav").split(";")[0]
            return response.content, content_type or "audio/wav"

    # Local fallback used by unit tests and legacy notes.
    if resolved_url:
        try:
            with open(resolved_url, "rb") as handle:
                return handle.read(), "audio/wav"
        except OSError:
            pass

    if audio_public_id:
        try:
            with open(audio_public_id, "rb") as handle:
                return handle.read(), "audio/wav"
        except OSError:
            pass

    raise FileNotFoundError("Audio asset could not be resolved from Cloudinary or local storage.")


async def process_meeting_audio(
    ctx: Optional[Dict[str, Any]],
    note_id: str,
    org_id: str,
    user_id: str,
    audio_public_id: str,
    audio_url: str,
) -> Dict[str, Any]:
    """ARQ task: transcribe, analyze, embed, and detect contradictions for one note."""
    note_id = str(note_id)
    org_id = str(org_id)
    user_id = str(user_id)

    note = await get_note_status_async(note_id, org_id=org_id)
    if not note:
        raise ValueError(f"Note {note_id} not found for org {org_id}.")

    title = str(note.get("title") or "Untitled Recording")
    created_at = str(note.get("created_at") or "")
    public_id = str(audio_public_id or note.get("audio_public_id") or "")

    await update_note_status_async(
        note_id,
        org_id=org_id,
        status="processing",
        error_message="",
        title=title,
        audio_public_id=public_id,
        audio_path="",
    )

    try:
        audio_bytes, content_type = await _fetch_audio_bytes(audio_url, public_id, org_id)
        if not audio_bytes:
            raise ValueError("Downloaded audio asset is empty.")

        transcription = await asyncio.to_thread(transcribe_audio, audio_bytes, content_type)
        transcript = str(transcription.get("transcript") or "").strip()
        if not transcript:
            raise ValueError("No speech detected in the uploaded audio.")

        utterances = transcription.get("utterances") or []
        deepgram_summary = transcription.get("deepgram_summary") or ""

        pending_commitments = await get_pending_commitments_async(org_id=org_id)
        analysis = await asyncio.to_thread(
            analyze_transcript,
            transcript,
            deepgram_summary,
            utterances,
            pending_commitments,
            created_at or None,
        )

        items = analysis.get("commitments") or analysis.get("action_items") or []
        fulfilled_ids = analysis.get("fulfilled_commitment_ids") or []
        summary = analysis.get("summary") or ""

        for commitment_id in fulfilled_ids:
            await update_commitment_status_async(commitment_id, "fulfilled", org_id=org_id)

        await save_note_async(
            note_id,
            title,
            transcript,
            created_at,
            summary=summary,
            action_items=items,
            audio_path="",
            utterances=utterances,
            org_id=org_id,
            user_id=user_id,
            audio_public_id=public_id,
            status="processing",
            error_message="",
        )

        await add_note_to_vector_db_async(
            note_id,
            title,
            transcript,
            created_at,
            summary=summary,
            utterances=utterances,
            org_id=org_id,
            user_id=user_id,
        )

        try:
            all_org_commitments = await get_commitments_async(org_id=org_id)
            historical = [c for c in all_org_commitments if c.get("note_id") != note_id]
            alerts = await asyncio.to_thread(
                detect_cross_meeting_intelligence,
                note_id,
                title,
                transcript,
                utterances,
                items,
                historical,
            )
            if alerts:
                await save_intelligence_alerts_async(alerts, org_id=org_id, user_id=user_id)
        except Exception:
            # Intelligence detection must never block a successful transcript.
            pass

        await update_note_status_async(
            note_id,
            org_id=org_id,
            status="ready",
            error_message="",
            title=title,
            audio_public_id=public_id,
            audio_path="",
        )
        return {
            "note_id": note_id,
            "org_id": org_id,
            "status": "ready",
            "utterances": len(utterances),
            "commitments": len(items),
        }

    except Exception as exc:
        await update_note_status_async(
            note_id,
            org_id=org_id,
            status="failed",
            error_message=str(exc)[:2000],
            title=title,
            audio_public_id=public_id,
            audio_path="",
        )
        raise


async def worker_startup(ctx: Dict[str, Any]) -> None:
    """Ensures the Supabase schema is present before processing jobs."""
    try:
        await init_db_async()
    except Exception as exc:
        print(f"[worker] Schema migration skipped or failed: {exc}")


def _safe_redis_settings() -> RedisSettings:
    """Keeps worker imports safe in offline CI where UPSTASH_REDIS_URL is unset."""
    try:
        return get_redis_settings()
    except Exception:
        return RedisSettings()


class WorkerSettings:
    functions = [process_meeting_audio]
    on_startup = worker_startup
    redis_settings = _safe_redis_settings()
    max_jobs = 5
    job_timeout = 900
    keep_result = 3600
    max_tries = 3
