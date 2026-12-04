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
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from arq import create_pool, cron
from arq.connections import ArqRedis, RedisSettings

logger = logging.getLogger(__name__)

try:
    from .ai_service import analyze_transcript, detect_cross_meeting_intelligence
    from .config import get_upstash_redis_url
    from .database import (
        clear_note_audio_async,
        get_commitments_async,
        get_note_status_async,
        get_notes_for_audio_cleanup_async,
        get_org_settings_async,
        get_pending_commitments_async,
        has_active_share_link_async,
        init_db_async,
        save_intelligence_alerts_async,
        save_note_async,
        update_commitment_status_async,
        update_note_status_async,
    )
    from .deepgram_service import transcribe_audio
    from .storage_cloudinary import delete_audio_object, get_audio_playback_url
    from .vector_store import add_note_to_vector_db_async
except (ImportError, ValueError):
    from backend.ai_service import analyze_transcript, detect_cross_meeting_intelligence
    from backend.config import get_upstash_redis_url
    from backend.database import (
        clear_note_audio_async,
        get_commitments_async,
        get_note_status_async,
        get_notes_for_audio_cleanup_async,
        get_org_settings_async,
        get_pending_commitments_async,
        has_active_share_link_async,
        init_db_async,
        save_intelligence_alerts_async,
        save_note_async,
        update_commitment_status_async,
        update_note_status_async,
    )
    from backend.deepgram_service import transcribe_audio
    from backend.storage_cloudinary import delete_audio_object, get_audio_playback_url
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


def _build_webhook_payload(
    note_id: str,
    org_id: str,
    title: str,
    summary: str,
    commitments: List[Dict[str, Any]],
    alerts: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Structured meeting-ready payload; also Slack-compatible via `text`."""
    verified_commitments = [
        c for c in (commitments or []) if isinstance(c, dict) and c.get("verified")
    ]
    return {
        "event": "meeting.ready",
        "note_id": str(note_id),
        "org_id": str(org_id),
        "title": title,
        "summary": summary or "",
        "commitments": commitments or [],
        "verified_commitments": verified_commitments,
        "alerts": alerts or [],
        # Slack incoming webhooks render this field; custom endpoints can ignore it.
        "text": f"Meeting ready: {title}",
    }


async def _dispatch_org_webhooks(
    org_id: str,
    note_id: str,
    title: str,
    summary: str,
    commitments: List[Dict[str, Any]],
    alerts: List[Dict[str, Any]],
) -> None:
    """
    Posts a meeting-ready summary to the org's Slack/custom webhooks.

    Webhook delivery is strictly best-effort: any configuration, network, or
    non-2xx response is logged and swallowed so the meeting job still succeeds.
    """
    try:
        settings = await get_org_settings_async(org_id=org_id)
    except Exception as exc:
        logger.warning("Could not load webhook settings for org %s: %s", org_id, exc)
        return

    urls: List[str] = []
    for key in ("slack_webhook_url", "custom_webhook_url"):
        url = (settings.get(key) or "").strip()
        if url:
            urls.append(url)
    if not urls:
        return

    payload = _build_webhook_payload(
        note_id, org_id, title, summary, commitments, alerts
    )
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            for url in urls:
                try:
                    response = await client.post(url, json=payload)
                    response.raise_for_status()
                except Exception as exc:
                    logger.warning(
                        "Webhook delivery failed for org %s (%s): %s",
                        org_id,
                        url.split("?")[0],
                        exc,
                    )
    except Exception as exc:
        # Client construction should never fail the job either.
        logger.warning("Webhook dispatcher error for org %s: %s", org_id, exc)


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

        # Zero Data Retention is an organization-level privacy control. Fail
        # closed (opt out) if settings cannot be read.
        try:
            org_settings = await get_org_settings_async(org_id=org_id)
        except Exception:
            org_settings = {}
        zero_data_retention = bool(org_settings.get("zero_data_retention", True))

        transcription = await asyncio.to_thread(
            transcribe_audio,
            audio_bytes,
            content_type,
            mip_opt_out=zero_data_retention,
        )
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

        alerts: List[Dict[str, Any]] = []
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

        # Outgoing integrations run after the note is durably `ready` and are
        # fully failure-isolated so a bad webhook can never fail the job.
        try:
            await _dispatch_org_webhooks(
                org_id,
                note_id,
                title,
                summary,
                items,
                alerts,
            )
        except Exception as exc:
            logger.warning("Webhook dispatch wrapper error for org %s: %s", org_id, exc)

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


def _note_age_days(created_at: Any) -> Optional[float]:
    if not created_at:
        return None
    raw = str(created_at).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if not parsed.tzinfo:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - parsed).total_seconds() / 86400.0


async def cleanup_expired_audio(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """
    ARQ cron: enforces each organization's audio retention window.

    Raw audio is deleted from Cloudinary once `created_at` is older than the
    organization's `retention_days`, unless the note still has an active,
    unrevoked public share link. Transcripts, decisions and commitments are
    always retained.
    """
    notes = await get_notes_for_audio_cleanup_async()
    settings_cache: Dict[str, Dict[str, Any]] = {}
    deleted: list[str] = []
    skipped_active_share: list[str] = []
    skipped_retention: list[str] = []
    errors: list[Dict[str, str]] = []

    for note in notes:
        note_id = str(note.get("id") or "")
        org_id = str(note.get("org_id") or "")
        if not note_id or not org_id:
            continue

        settings = settings_cache.get(org_id)
        if settings is None:
            try:
                settings = await get_org_settings_async(org_id=org_id)
                settings_cache[org_id] = settings
            except Exception as exc:
                errors.append({"note_id": note_id, "error": str(exc)[:300]})
                continue

        retention_days = int(settings.get("retention_days") or 30)
        age_days = _note_age_days(note.get("created_at"))
        if age_days is None or age_days < retention_days:
            skipped_retention.append(note_id)
            continue

        try:
            if await has_active_share_link_async(note_id, org_id=org_id):
                skipped_active_share.append(note_id)
                continue
        except Exception as exc:
            # Fail safe: never delete audio we cannot prove is unshared.
            errors.append({"note_id": note_id, "error": str(exc)[:300]})
            continue

        audio_reference = str(note.get("audio_public_id") or note.get("audio_path") or "")
        try:
            if audio_reference:
                await asyncio.to_thread(delete_audio_object, audio_reference)
            await clear_note_audio_async(note_id, org_id=org_id)
            deleted.append(note_id)
        except Exception as exc:
            errors.append({"note_id": note_id, "error": str(exc)[:300]})

    return {
        "scanned": len(notes),
        "deleted": deleted,
        "skipped_active_share": skipped_active_share,
        "skipped_retention": skipped_retention,
        "errors": errors,
    }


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
    cron_jobs = [cron(cleanup_expired_audio, hour=3, minute=0)]
    on_startup = worker_startup
    redis_settings = _safe_redis_settings()
    max_jobs = 5
    job_timeout = 900
    keep_result = 3600
    max_tries = 3
