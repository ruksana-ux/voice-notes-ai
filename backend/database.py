import asyncio
import concurrent.futures
import json
import os
import weakref
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import asyncpg
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

try:
    from .config import (
        DEFAULT_ORG_ID,
        DEFAULT_USER_ID,
        get_async_database_url,
        get_raw_postgres_url,
    )
except (ImportError, ValueError):
    try:
        from backend.config import (
            DEFAULT_ORG_ID,
            DEFAULT_USER_ID,
            get_async_database_url,
            get_raw_postgres_url,
        )
    except (ImportError, ValueError):
        from config import (
            DEFAULT_ORG_ID,
            DEFAULT_USER_ID,
            get_async_database_url,
            get_raw_postgres_url,
        )

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# Cache one AsyncEngine per running event loop to prevent "Event loop is closed"
# across FastAPI TestClient, uvicorn, and Streamlit sync-wrapper invocations.
_loop_engines: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, AsyncEngine]" = weakref.WeakKeyDictionary()


def _get_engine() -> AsyncEngine:
    db_url = get_async_database_url()
    if not db_url:
        raise RuntimeError("DATABASE_URL is not configured.")
    loop = asyncio.get_running_loop()
    engine = _loop_engines.get(loop)
    if engine is None:
        engine = create_async_engine(
            db_url,
            pool_pre_ping=True,
            connect_args={"statement_cache_size": 0},
        )
        _loop_engines[loop] = engine
    return engine


def _get_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(_get_engine(), expire_on_commit=False, class_=AsyncSession)


def _run_sync(coro):
    """Runs an async coroutine safely from synchronous contexts (e.g. Streamlit)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


async def _set_rls_org(session: AsyncSession, org_id: str) -> None:
    await session.execute(
        text("SELECT set_config('app.current_org_id', :org_id, true)"),
        {"org_id": str(org_id)},
    )


async def init_db_async() -> None:
    """Idempotently runs backend/schema.sql against Supabase PostgreSQL."""
    raw_url = get_raw_postgres_url()
    if not raw_url:
        return
    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"Schema file not found: {SCHEMA_PATH}")

    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = await asyncpg.connect(raw_url, statement_cache_size=0)
    try:
        await conn.execute(schema_sql)
    finally:
        await conn.close()


def init_db() -> None:
    _run_sync(init_db_async())


async def save_note_async(
    note_id: str,
    title: str,
    transcript: str,
    created_at: str,
    summary: str = "",
    action_items: Optional[List[Any]] = None,
    audio_path: str = "",
    utterances: Optional[List[Any]] = None,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
    audio_public_id: str = "",
    status: str = "ready",
    error_message: str = "",
) -> None:
    if action_items is None:
        action_items = []
    action_items_str = json.dumps(action_items) if isinstance(action_items, (list, dict)) else str(action_items)
    utterances_str = (
        json.dumps(utterances)
        if isinstance(utterances, (list, dict))
        else (str(utterances) if utterances is not None else "[]")
    )

    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            await session.execute(
                text("""
                    INSERT INTO notes
                    (id, org_id, user_id, title, transcript, created_at, summary, action_items, audio_path, audio_public_id, status, error_message, utterances_json)
                    VALUES (:id, :org_id, :user_id, :title, :transcript, :created_at, :summary, :action_items, :audio_path, :audio_public_id, :status, :error_message, :utterances_json)
                    ON CONFLICT (id) DO UPDATE SET
                        org_id = EXCLUDED.org_id,
                        user_id = EXCLUDED.user_id,
                        title = EXCLUDED.title,
                        transcript = EXCLUDED.transcript,
                        created_at = EXCLUDED.created_at,
                        summary = EXCLUDED.summary,
                        action_items = EXCLUDED.action_items,
                        audio_path = EXCLUDED.audio_path,
                        audio_public_id = EXCLUDED.audio_public_id,
                        status = EXCLUDED.status,
                        error_message = EXCLUDED.error_message,
                        utterances_json = EXCLUDED.utterances_json
                """),
                {
                    "id": str(note_id),
                    "org_id": str(org_id),
                    "user_id": str(user_id),
                    "title": str(title),
                    "transcript": str(transcript),
                    "created_at": str(created_at),
                    "summary": str(summary or ""),
                    "action_items": action_items_str,
                    "audio_path": str(audio_path or ""),
                    "audio_public_id": str(audio_public_id or ""),
                    "status": str(status or "ready"),
                    "error_message": str(error_message or ""),
                    "utterances_json": utterances_str,
                },
            )

    if isinstance(action_items, list) and action_items:
        await sync_note_commitments_async(
            note_id,
            title,
            created_at,
            action_items,
            org_id=org_id,
            user_id=user_id,
        )


def save_note(
    note_id: str,
    title: str,
    transcript: str,
    created_at: str,
    summary: str = "",
    action_items: Optional[List[Any]] = None,
    audio_path: str = "",
    utterances: Optional[List[Any]] = None,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
    audio_public_id: str = "",
    status: str = "ready",
    error_message: str = "",
) -> None:
    _run_sync(
        save_note_async(
            note_id,
            title,
            transcript,
            created_at,
            summary=summary,
            action_items=action_items,
            audio_path=audio_path,
            utterances=utterances,
            org_id=org_id,
            user_id=user_id,
            audio_public_id=audio_public_id,
            status=status,
            error_message=error_message,
        )
    )


async def create_pending_note_async(
    note_id: str,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
    title: str = "Untitled Recording",
    status: str = "uploading",
    audio_public_id: str = "",
    audio_path: str = "",
    created_at: Optional[str] = None,
) -> None:
    ts = created_at or datetime.now(timezone.utc).isoformat()
    await save_note_async(
        note_id=note_id,
        title=title,
        transcript="",
        created_at=ts,
        summary="",
        action_items=[],
        audio_path=audio_path,
        utterances=[],
        org_id=org_id,
        user_id=user_id,
        audio_public_id=audio_public_id,
        status=status,
        error_message="",
    )


def create_pending_note(
    note_id: str,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
    title: str = "Untitled Recording",
    status: str = "uploading",
    audio_public_id: str = "",
    audio_path: str = "",
    created_at: Optional[str] = None,
) -> None:
    _run_sync(
        create_pending_note_async(
            note_id=note_id,
            org_id=org_id,
            user_id=user_id,
            title=title,
            status=status,
            audio_public_id=audio_public_id,
            audio_path=audio_path,
            created_at=created_at,
        )
    )


async def update_note_status_async(
    note_id: str,
    org_id: str = DEFAULT_ORG_ID,
    status: str = "processing",
    error_message: str = "",
    title: Optional[str] = None,
    audio_public_id: Optional[str] = None,
    audio_path: Optional[str] = None,
) -> bool:
    fields = ["status = :status", "error_message = :error_message"]
    params: Dict[str, Any] = {
        "id": str(note_id),
        "org_id": str(org_id),
        "status": str(status),
        "error_message": str(error_message or ""),
    }
    if title is not None:
        fields.append("title = :title")
        params["title"] = str(title)
    if audio_public_id is not None:
        fields.append("audio_public_id = :audio_public_id")
        params["audio_public_id"] = str(audio_public_id)
    if audio_path is not None:
        fields.append("audio_path = :audio_path")
        params["audio_path"] = str(audio_path)

    query = f"UPDATE notes SET {', '.join(fields)} WHERE id = :id AND org_id = :org_id"
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(text(query), params)
            return (res.rowcount or 0) > 0


def update_note_status(
    note_id: str,
    org_id: str = DEFAULT_ORG_ID,
    status: str = "processing",
    error_message: str = "",
    title: Optional[str] = None,
    audio_public_id: Optional[str] = None,
    audio_path: Optional[str] = None,
) -> bool:
    return _run_sync(
        update_note_status_async(
            note_id=note_id,
            org_id=org_id,
            status=status,
            error_message=error_message,
            title=title,
            audio_public_id=audio_public_id,
            audio_path=audio_path,
        )
    )


async def get_note_status_async(note_id: str, org_id: str = DEFAULT_ORG_ID) -> Optional[Dict[str, Any]]:
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(
                text("SELECT id, org_id, title, status, error_message, audio_public_id, audio_path, created_at FROM notes WHERE id = :id AND org_id = :org_id"),
                {"id": str(note_id), "org_id": str(org_id)},
            )
            row = res.mappings().first()
            return dict(row) if row else None


def get_note_status(note_id: str, org_id: str = DEFAULT_ORG_ID) -> Optional[Dict[str, Any]]:
    return _run_sync(get_note_status_async(note_id, org_id=org_id))


async def sync_note_commitments_async(
    note_id: str,
    note_title: str,
    created_at: str,
    items: list,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
) -> None:
    """Saves or updates commitments and decisions extracted from a note."""
    records = []
    for itm in items:
        if isinstance(itm, str):
            records.append({
                "id": str(uuid4()),
                "org_id": str(org_id),
                "user_id": str(user_id),
                "note_id": str(note_id),
                "note_title": str(note_title),
                "owner": "Speaker 1",
                "commitment_text": itm.strip(),
                "item_type": "commitment",
                "deadline": "No deadline",
                "status": "pending",
                "speaker": "Speaker 1",
                "start_time": 0.0,
                "created_at": str(created_at),
            })
        elif isinstance(itm, dict):
            c_id = str(itm.get("id") or uuid4())
            c_text = str(itm.get("task") or itm.get("text") or itm.get("commitment_text") or "").strip()
            if not c_text:
                continue
            owner = str(itm.get("owner") or itm.get("speaker") or "Speaker 1")
            speaker = str(itm.get("speaker") or owner)
            item_type = str(itm.get("item_type") or "commitment").lower()
            if item_type not in ["decision", "commitment"]:
                item_type = "commitment"
            deadline = str(itm.get("deadline") or "No deadline")
            status = str(itm.get("status") or "pending").lower()
            if status not in ["pending", "fulfilled", "overdue"]:
                status = "fulfilled" if item_type == "decision" else "pending"
            start_t = float(itm.get("start_time", itm.get("start", 0.0)))

            records.append({
                "id": c_id,
                "org_id": str(org_id),
                "user_id": str(user_id),
                "note_id": str(note_id),
                "note_title": str(note_title),
                "owner": owner,
                "commitment_text": c_text,
                "item_type": item_type,
                "deadline": deadline,
                "status": status,
                "speaker": speaker,
                "start_time": start_t,
                "created_at": str(created_at),
            })

    if not records:
        return

    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            for r in records:
                await session.execute(
                    text("""
                        INSERT INTO commitments
                        (id, org_id, user_id, note_id, note_title, owner, commitment_text, item_type, deadline, status, speaker, start_time, created_at)
                        VALUES (:id, :org_id, :user_id, :note_id, :note_title, :owner, :commitment_text, :item_type, :deadline, :status, :speaker, :start_time, :created_at)
                        ON CONFLICT (id) DO UPDATE SET
                            org_id = EXCLUDED.org_id,
                            user_id = EXCLUDED.user_id,
                            note_id = EXCLUDED.note_id,
                            note_title = EXCLUDED.note_title,
                            owner = EXCLUDED.owner,
                            commitment_text = EXCLUDED.commitment_text,
                            item_type = EXCLUDED.item_type,
                            deadline = EXCLUDED.deadline,
                            status = EXCLUDED.status,
                            speaker = EXCLUDED.speaker,
                            start_time = EXCLUDED.start_time,
                            created_at = EXCLUDED.created_at
                    """),
                    r,
                )


def sync_note_commitments(
    note_id: str,
    note_title: str,
    created_at: str,
    items: list,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
) -> None:
    _run_sync(
        sync_note_commitments_async(
            note_id, note_title, created_at, items, org_id=org_id, user_id=user_id
        )
    )


async def get_commitments_async(
    status: Optional[str] = None,
    owner: Optional[str] = None,
    item_type: Optional[str] = None,
    note_id: Optional[str] = None,
    org_id: str = DEFAULT_ORG_ID,
) -> List[Dict[str, Any]]:
    query = "SELECT * FROM commitments WHERE org_id = :org_id"
    params: Dict[str, Any] = {"org_id": str(org_id)}
    if status and status.lower() != "all":
        query += " AND LOWER(status) = :status"
        params["status"] = status.lower()
    if owner and owner.lower() != "all":
        query += " AND LOWER(owner) = :owner"
        params["owner"] = owner.lower()
    if item_type and item_type.lower() != "all":
        query += " AND LOWER(item_type) = :item_type"
        params["item_type"] = item_type.lower()
    if note_id:
        query += " AND note_id = :note_id"
        params["note_id"] = str(note_id)
    query += " ORDER BY created_at DESC"

    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(text(query), params)
            return [dict(r) for r in res.mappings().all()]


def get_commitments(
    status: Optional[str] = None,
    owner: Optional[str] = None,
    item_type: Optional[str] = None,
    note_id: Optional[str] = None,
    org_id: str = DEFAULT_ORG_ID,
) -> List[Dict[str, Any]]:
    return _run_sync(
        get_commitments_async(
            status=status, owner=owner, item_type=item_type, note_id=note_id, org_id=org_id
        )
    )


async def get_pending_commitments_async(org_id: str = DEFAULT_ORG_ID) -> List[Dict[str, Any]]:
    return await get_commitments_async(status="pending", org_id=org_id)


def get_pending_commitments(org_id: str = DEFAULT_ORG_ID) -> List[Dict[str, Any]]:
    return _run_sync(get_pending_commitments_async(org_id=org_id))


async def update_commitment_status_async(
    commitment_id: str,
    new_status: str,
    org_id: str = DEFAULT_ORG_ID,
) -> bool:
    clean_status = new_status.lower().strip()
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(
                text("""
                    UPDATE commitments
                    SET status = :status
                    WHERE id = :id AND org_id = :org_id
                """),
                {"status": clean_status, "id": str(commitment_id), "org_id": str(org_id)},
            )
            return (res.rowcount or 0) > 0


def update_commitment_status(
    commitment_id: str,
    new_status: str,
    org_id: str = DEFAULT_ORG_ID,
) -> bool:
    return _run_sync(update_commitment_status_async(commitment_id, new_status, org_id=org_id))


async def delete_commitments_by_note_id_async(note_id: str, org_id: str = DEFAULT_ORG_ID) -> int:
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(
                text("DELETE FROM commitments WHERE note_id = :note_id AND org_id = :org_id"),
                {"note_id": str(note_id), "org_id": str(org_id)},
            )
            return res.rowcount or 0


def delete_commitments_by_note_id(note_id: str, org_id: str = DEFAULT_ORG_ID) -> int:
    return _run_sync(delete_commitments_by_note_id_async(note_id, org_id=org_id))


def _hydrate_note_row(d: Dict[str, Any]) -> Dict[str, Any]:
    try:
        d["action_items"] = json.loads(d.get("action_items") or "[]")
    except Exception:
        d["action_items"] = []
    try:
        d["utterances"] = json.loads(d.get("utterances_json") or "[]")
    except Exception:
        d["utterances"] = []
    if not d.get("status"):
        d["status"] = "ready"
    if not d.get("audio_url"):
        try:
            try:
                from .storage_cloudinary import get_audio_playback_url
            except (ImportError, ValueError):
                from backend.storage_cloudinary import get_audio_playback_url
            pid = d.get("audio_public_id") or d.get("audio_path") or ""
            d["audio_url"] = get_audio_playback_url(pid, org_id=d.get("org_id")) if pid else ""
        except Exception:
            d["audio_url"] = d.get("audio_path") or ""
    return d


async def get_all_notes_async(org_id: str = DEFAULT_ORG_ID) -> List[Dict[str, Any]]:
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(
                text("""
                    SELECT * FROM notes
                    WHERE org_id = :org_id
                    ORDER BY created_at DESC
                """),
                {"org_id": str(org_id)},
            )
            return [_hydrate_note_row(dict(r)) for r in res.mappings().all()]


def get_all_notes(org_id: str = DEFAULT_ORG_ID) -> List[Dict[str, Any]]:
    return _run_sync(get_all_notes_async(org_id=org_id))


async def get_note_by_id_async(note_id: str, org_id: str = DEFAULT_ORG_ID) -> Optional[Dict[str, Any]]:
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(
                text("SELECT * FROM notes WHERE id = :id AND org_id = :org_id"),
                {"id": str(note_id), "org_id": str(org_id)},
            )
            row = res.mappings().first()
            if not row:
                return None
            return _hydrate_note_row(dict(row))


def get_note_by_id(note_id: str, org_id: str = DEFAULT_ORG_ID) -> Optional[Dict[str, Any]]:
    return _run_sync(get_note_by_id_async(note_id, org_id=org_id))


async def delete_note_async(note_id: str, org_id: str = DEFAULT_ORG_ID) -> bool:
    """
    Deletes the note record, associated commitments, intelligence alerts,
    Cloudinary cloud audio object, and physical fallback audio file for org_id (Zero-Orphan Storage).
    """
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            row_res = await session.execute(
                text("SELECT audio_path, audio_public_id FROM notes WHERE id = :id AND org_id = :org_id"),
                {"id": str(note_id), "org_id": str(org_id)},
            )
            row = row_res.mappings().first()
            if not row:
                return False

            audio_path = row.get("audio_path") or ""
            audio_public_id = row.get("audio_public_id") or ""

            await session.execute(
                text("DELETE FROM commitments WHERE note_id = :note_id AND org_id = :org_id"),
                {"note_id": str(note_id), "org_id": str(org_id)},
            )
            await session.execute(
                text("""
                    DELETE FROM intelligence_alerts
                    WHERE org_id = :org_id AND (old_note_id = :note_id OR new_note_id = :note_id)
                """),
                {"note_id": str(note_id), "org_id": str(org_id)},
            )
            del_res = await session.execute(
                text("DELETE FROM notes WHERE id = :id AND org_id = :org_id"),
                {"id": str(note_id), "org_id": str(org_id)},
            )
            deleted = (del_res.rowcount or 0) > 0

    if deleted:
        if audio_public_id:
            try:
                try:
                    from .storage_cloudinary import delete_audio_object
                except (ImportError, ValueError):
                    from backend.storage_cloudinary import delete_audio_object
                delete_audio_object(audio_public_id)
            except Exception:
                pass
        if audio_path and os.path.exists(audio_path):
            try:
                os.remove(audio_path)
            except Exception:
                pass

    return deleted


def delete_note(note_id: str, org_id: str = DEFAULT_ORG_ID) -> bool:
    return _run_sync(delete_note_async(note_id, org_id=org_id))


# ---------------------------------------------------------------------------
# Cross-Meeting Intelligence Alerts Database Operations
# ---------------------------------------------------------------------------

async def save_intelligence_alert_async(
    alert: dict,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
) -> str:
    alert_id = str(alert.get("id") or uuid4())
    created_at = str(alert.get("created_at") or datetime.now(timezone.utc).isoformat())

    params = {
        "id": alert_id,
        "org_id": str(org_id),
        "user_id": str(user_id),
        "alert_type": str(alert.get("alert_type") or "contradiction"),
        "severity": str(alert.get("severity") or "medium"),
        "title": str(alert.get("title") or "Cross-Meeting Alert"),
        "explanation": str(alert.get("explanation") or ""),
        "old_note_id": str(alert.get("old_note_id") or ""),
        "old_note_title": str(alert.get("old_note_title") or ""),
        "old_speaker": str(alert.get("old_speaker") or "Speaker 1"),
        "old_start_time": float(alert.get("old_start_time") or 0.0),
        "new_note_id": str(alert.get("new_note_id") or ""),
        "new_note_title": str(alert.get("new_note_title") or ""),
        "new_speaker": str(alert.get("new_speaker") or "Speaker 1"),
        "new_start_time": float(alert.get("new_start_time") or 0.0),
        "status": str(alert.get("status") or "active").lower(),
        "created_at": created_at,
    }

    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            await session.execute(
                text("""
                    INSERT INTO intelligence_alerts
                    (id, org_id, user_id, alert_type, severity, title, explanation,
                     old_note_id, old_note_title, old_speaker, old_start_time,
                     new_note_id, new_note_title, new_speaker, new_start_time,
                     status, created_at)
                    VALUES
                    (:id, :org_id, :user_id, :alert_type, :severity, :title, :explanation,
                     :old_note_id, :old_note_title, :old_speaker, :old_start_time,
                     :new_note_id, :new_note_title, :new_speaker, :new_start_time,
                     :status, :created_at)
                    ON CONFLICT (id) DO UPDATE SET
                        org_id = EXCLUDED.org_id,
                        user_id = EXCLUDED.user_id,
                        alert_type = EXCLUDED.alert_type,
                        severity = EXCLUDED.severity,
                        title = EXCLUDED.title,
                        explanation = EXCLUDED.explanation,
                        old_note_id = EXCLUDED.old_note_id,
                        old_note_title = EXCLUDED.old_note_title,
                        old_speaker = EXCLUDED.old_speaker,
                        old_start_time = EXCLUDED.old_start_time,
                        new_note_id = EXCLUDED.new_note_id,
                        new_note_title = EXCLUDED.new_note_title,
                        new_speaker = EXCLUDED.new_speaker,
                        new_start_time = EXCLUDED.new_start_time,
                        status = EXCLUDED.status,
                        created_at = EXCLUDED.created_at
                """),
                params,
            )
    return alert_id


def save_intelligence_alert(
    alert: dict,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
) -> str:
    return _run_sync(save_intelligence_alert_async(alert, org_id=org_id, user_id=user_id))


async def save_intelligence_alerts_async(
    alerts: list,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
) -> List[str]:
    saved_ids = []
    for a in alerts:
        if isinstance(a, dict):
            saved_ids.append(await save_intelligence_alert_async(a, org_id=org_id, user_id=user_id))
    return saved_ids


def save_intelligence_alerts(
    alerts: list,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
) -> List[str]:
    return _run_sync(save_intelligence_alerts_async(alerts, org_id=org_id, user_id=user_id))


async def get_intelligence_alerts_async(
    status: Optional[str] = None,
    alert_type: Optional[str] = None,
    note_id: Optional[str] = None,
    org_id: str = DEFAULT_ORG_ID,
) -> List[Dict[str, Any]]:
    query = "SELECT * FROM intelligence_alerts WHERE org_id = :org_id"
    params: Dict[str, Any] = {"org_id": str(org_id)}
    if status and status.lower() != "all":
        query += " AND LOWER(status) = :status"
        params["status"] = status.lower()
    if alert_type and alert_type.lower() != "all":
        query += " AND LOWER(alert_type) = :alert_type"
        params["alert_type"] = alert_type.lower()
    if note_id:
        query += " AND (old_note_id = :note_id OR new_note_id = :note_id)"
        params["note_id"] = str(note_id)
    query += " ORDER BY created_at DESC"

    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(text(query), params)
            return [dict(r) for r in res.mappings().all()]


def get_intelligence_alerts(
    status: Optional[str] = None,
    alert_type: Optional[str] = None,
    note_id: Optional[str] = None,
    org_id: str = DEFAULT_ORG_ID,
) -> List[Dict[str, Any]]:
    return _run_sync(
        get_intelligence_alerts_async(
            status=status, alert_type=alert_type, note_id=note_id, org_id=org_id
        )
    )


async def update_alert_status_async(
    alert_id: str,
    new_status: str,
    org_id: str = DEFAULT_ORG_ID,
) -> bool:
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(
                text("""
                    UPDATE intelligence_alerts
                    SET status = :status
                    WHERE id = :id AND org_id = :org_id
                """),
                {"status": new_status.lower(), "id": str(alert_id), "org_id": str(org_id)},
            )
            return (res.rowcount or 0) > 0


def update_alert_status(
    alert_id: str,
    new_status: str,
    org_id: str = DEFAULT_ORG_ID,
) -> bool:
    return _run_sync(update_alert_status_async(alert_id, new_status, org_id=org_id))


async def delete_alerts_by_note_id_async(note_id: str, org_id: str = DEFAULT_ORG_ID) -> int:
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(
                text("""
                    DELETE FROM intelligence_alerts
                    WHERE org_id = :org_id AND (old_note_id = :note_id OR new_note_id = :note_id)
                """),
                {"note_id": str(note_id), "org_id": str(org_id)},
            )
            return res.rowcount or 0


def delete_alerts_by_note_id(note_id: str, org_id: str = DEFAULT_ORG_ID) -> int:
    return _run_sync(delete_alerts_by_note_id_async(note_id, org_id=org_id))
