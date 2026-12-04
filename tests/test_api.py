import asyncio
import json
import os
import math
import base64
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch, MagicMock, AsyncMock
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

# Force deterministic offline LLM / Deepgram settings while preserving DATABASE_URL if configured
os.environ["TESTING"] = "true"
os.environ.setdefault("DEEPGRAM_API_KEY", "test_dummy_key")
os.environ["DEV_BYPASS_AUTH"] = "true"
for _llm_key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(_llm_key, None)

from backend.main import app
from backend.auth import get_current_tenant, get_current_org_role
from backend.config import MAX_AUDIO_SIZE
from backend.database import (
    init_db,
    get_commitments,
    get_note_by_id,
    get_intelligence_alerts,
)

# ---------------------------------------------------------------------------
# Optional In-Memory Async Store Fallback for Offline CI (when DATABASE_URL is unset)
# When DATABASE_URL IS set (e.g., local / Supabase), tests run against live Supabase pgvector!
# ---------------------------------------------------------------------------
_USE_LIVE_SUPABASE = bool(os.getenv("DATABASE_URL", "").strip())

if not _USE_LIVE_SUPABASE:
    import backend.database as _db_mod
    import backend.vector_store as _vs_mod
    import backend.main as _main_mod
    import backend.worker as _worker_mod

    _MEM_NOTES = {}
    _MEM_COMMITMENTS = {}
    _MEM_ALERTS = {}
    _MEM_VECTORS = {}
    _MEM_SHARE_LINKS = {}
    _MEM_ORG_SETTINGS = {}

    def _cosine_dist(a, b):
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a)) or 1.0
        nb = math.sqrt(sum(y * y for y in b)) or 1.0
        return 1.0 - (dot / (na * nb))

    async def _mem_init_db_async():
        return None

    async def _mem_save_note_async(
        note_id, title, transcript, created_at, summary="", action_items=None,
        audio_path="", utterances=None, org_id="org_dev_default", user_id="user_dev_default",
        audio_public_id="", status="ready", error_message=""
    ):
        _MEM_NOTES[note_id] = {
            "id": note_id,
            "org_id": org_id,
            "user_id": user_id,
            "title": title,
            "transcript": transcript,
            "created_at": created_at,
            "summary": summary or "",
            "action_items": action_items or [],
            "audio_path": audio_path or "",
            "audio_public_id": audio_public_id or "",
            "status": status or "ready",
            "error_message": error_message or "",
            "speaker_map": {},
            "utterances": utterances or [],
            "utterances_json": json.dumps(utterances or []),
        }
        if isinstance(action_items, list) and action_items:
            for itm in action_items:
                if isinstance(itm, dict):
                    cid = str(itm.get("id") or uuid4())
                    _MEM_COMMITMENTS[cid] = {
                        "id": cid,
                        "org_id": org_id,
                        "user_id": user_id,
                        "note_id": note_id,
                        "note_title": title,
                        "owner": itm.get("owner", "Speaker 1"),
                        "commitment_text": itm.get("commitment_text") or itm.get("task") or "",
                        "item_type": itm.get("item_type", "commitment"),
                        "deadline": itm.get("deadline", "No deadline"),
                        "status": itm.get("status", "pending"),
                        "speaker": itm.get("speaker", "Speaker 1"),
                        "speaker_id": itm.get("speaker_id") or itm.get("speaker", "Speaker 1"),
                        "verified": bool(itm.get("verified", False)),
                        "verified_by": itm.get("verified_by"),
                        "start_time": float(itm.get("start_time", 0.0)),
                        "created_at": created_at,
                    }

    async def _mem_get_all_notes_async(org_id="org_dev_default"):
        return sorted(
            [n for n in _MEM_NOTES.values() if n["org_id"] == org_id],
            key=lambda x: x["created_at"],
            reverse=True,
        )

    async def _mem_get_note_by_id_async(note_id, org_id="org_dev_default"):
        n = _MEM_NOTES.get(note_id)
        if not n or n["org_id"] != org_id:
            return None
        result = dict(n)
        result["audio_url"] = (
            f"https://res.cloudinary.com/demo/video/upload/{n['audio_public_id']}"
            if n.get("audio_public_id")
            else (n.get("audio_path") or "")
        )
        return result

    async def _mem_create_pending_note_async(
        note_id, org_id="org_dev_default", user_id="user_dev_default",
        title="Untitled Recording", status="uploading", audio_public_id="",
        audio_path="", created_at=None,
    ):
        from datetime import datetime, timezone
        await _mem_save_note_async(
            note_id, title, "", created_at or datetime.now(timezone.utc).isoformat(),
            summary="", action_items=[], audio_path=audio_path, utterances=[],
            org_id=org_id, user_id=user_id, audio_public_id=audio_public_id,
            status=status,
        )

    async def _mem_update_note_status_async(
        note_id, org_id="org_dev_default", status="processing", error_message="",
        title=None, audio_public_id=None, audio_path=None,
    ):
        n = _MEM_NOTES.get(note_id)
        if not n or n["org_id"] != org_id:
            return False
        n["status"] = status
        n["error_message"] = error_message or ""
        if title is not None:
            n["title"] = title
        if audio_public_id is not None:
            n["audio_public_id"] = audio_public_id
        if audio_path is not None:
            n["audio_path"] = audio_path
        return True

    async def _mem_get_note_status_async(note_id, org_id="org_dev_default"):
        n = _MEM_NOTES.get(note_id)
        if not n or n["org_id"] != org_id:
            return None
        return {
            "id": n["id"],
            "org_id": n["org_id"],
            "title": n["title"],
            "status": n.get("status", "ready"),
            "error_message": n.get("error_message", ""),
            "audio_public_id": n.get("audio_public_id", ""),
            "audio_path": n.get("audio_path", ""),
            "created_at": n["created_at"],
        }

    async def _mem_delete_note_async(note_id, org_id="org_dev_default"):
        n = _MEM_NOTES.get(note_id)
        if not n or n["org_id"] != org_id:
            return False
        audio_path = n.get("audio_path", "")
        audio_public_id = n.get("audio_public_id", "")
        del _MEM_NOTES[note_id]
        for cid in [k for k, v in _MEM_COMMITMENTS.items() if v["note_id"] == note_id and v["org_id"] == org_id]:
            del _MEM_COMMITMENTS[cid]
        for aid in [k for k, v in _MEM_ALERTS.items() if v["org_id"] == org_id and (v["old_note_id"] == note_id or v["new_note_id"] == note_id)]:
            del _MEM_ALERTS[aid]
        if audio_public_id:
            try:
                from backend.storage_cloudinary import delete_audio_object
                delete_audio_object(audio_public_id)
            except Exception:
                pass
        if audio_path and os.path.exists(audio_path):
            os.remove(audio_path)
        return True

    async def _mem_get_commitments_async(status=None, owner=None, item_type=None, note_id=None, org_id="org_dev_default"):
        res = [c for c in _MEM_COMMITMENTS.values() if c["org_id"] == org_id]
        if status and status.lower() != "all":
            res = [c for c in res if c["status"].lower() == status.lower()]
        if owner and owner.lower() != "all":
            res = [c for c in res if (c.get("owner") or "").lower() == owner.lower()]
        if item_type and item_type.lower() != "all":
            res = [c for c in res if c["item_type"].lower() == item_type.lower()]
        if note_id:
            res = [c for c in res if c["note_id"] == note_id]
        return sorted(res, key=lambda x: x["created_at"], reverse=True)

    async def _mem_get_pending_commitments_async(org_id="org_dev_default"):
        return await _mem_get_commitments_async(status="pending", org_id=org_id)

    async def _mem_update_commitment_status_async(commitment_id, new_status, org_id="org_dev_default"):
        c = _MEM_COMMITMENTS.get(commitment_id)
        if not c or c["org_id"] != org_id:
            return False
        c["status"] = new_status.lower()
        return True

    async def _mem_save_intelligence_alerts_async(alerts, org_id="org_dev_default", user_id="user_dev_default"):
        ids = []
        for a in alerts:
            aid = str(a.get("id") or uuid4())
            rec = dict(a)
            rec["id"] = aid
            rec["org_id"] = org_id
            rec["user_id"] = user_id
            _MEM_ALERTS[aid] = rec
            ids.append(aid)
        return ids

    async def _mem_get_intelligence_alerts_async(status=None, alert_type=None, note_id=None, org_id="org_dev_default"):
        res = [a for a in _MEM_ALERTS.values() if a["org_id"] == org_id]
        if status and status.lower() != "all":
            res = [a for a in res if a["status"].lower() == status.lower()]
        if alert_type and alert_type.lower() != "all":
            res = [a for a in res if a["alert_type"].lower() == alert_type.lower()]
        if note_id:
            res = [a for a in res if a.get("old_note_id") == note_id or a.get("new_note_id") == note_id]
        return res

    async def _mem_update_alert_status_async(alert_id, new_status, org_id="org_dev_default"):
        a = _MEM_ALERTS.get(alert_id)
        if not a or a["org_id"] != org_id:
            return False
        a["status"] = new_status.lower()
        return True

    # --- Phase 3A offline fallbacks: speakers, verification, sharing, settings ---

    async def _mem_update_note_speaker_map_async(note_id, speaker_map, org_id="org_dev_default"):
        n = _MEM_NOTES.get(note_id)
        if not n or n["org_id"] != org_id:
            return False
        n["speaker_map"] = dict(speaker_map or {})
        return True

    async def _mem_get_commitment_by_id_async(commitment_id, org_id="org_dev_default"):
        c = _MEM_COMMITMENTS.get(commitment_id)
        if not c or c["org_id"] != org_id:
            return None
        return dict(c)

    async def _mem_update_commitment_verification_async(
        commitment_id, verified, verified_by=None, org_id="org_dev_default"
    ):
        c = _MEM_COMMITMENTS.get(commitment_id)
        if not c or c["org_id"] != org_id:
            return False
        c["verified"] = bool(verified)
        c["verified_by"] = verified_by
        return True

    async def _mem_create_share_link_async(
        note_id, org_id, token, hide_transcript=False, expires_at=None
    ):
        from datetime import datetime, timezone
        if isinstance(expires_at, datetime):
            expires_iso = expires_at.isoformat()
        elif expires_at:
            expires_iso = str(expires_at)
        else:
            expires_iso = None
        record = {
            "id": str(uuid4()),
            "note_id": str(note_id),
            "org_id": str(org_id),
            "token": str(token),
            "hide_transcript": bool(hide_transcript),
            "expires_at": expires_iso,
            "revoked": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _MEM_SHARE_LINKS[str(token)] = record
        return dict(record)

    async def _mem_get_share_link_by_token_async(token):
        record = _MEM_SHARE_LINKS.get(str(token))
        return dict(record) if record else None

    async def _mem_revoke_share_links_for_note_async(note_id, org_id="org_dev_default"):
        count = 0
        for record in _MEM_SHARE_LINKS.values():
            if (
                record["note_id"] == note_id
                and record["org_id"] == org_id
                and not record["revoked"]
            ):
                record["revoked"] = True
                count += 1
        return count

    async def _mem_has_active_share_link_async(note_id, org_id="org_dev_default"):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        for record in _MEM_SHARE_LINKS.values():
            if record["note_id"] != note_id or record["org_id"] != org_id:
                continue
            if record["revoked"]:
                continue
            expires = record.get("expires_at")
            if not expires:
                return True
            raw = str(expires)
            if raw.endswith("Z"):
                raw = raw[:-1] + "+00:00"
            try:
                parsed = datetime.fromisoformat(raw)
                if not parsed.tzinfo:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                if parsed > now:
                    return True
            except ValueError:
                return True
        return False

    async def _mem_get_org_settings_async(org_id="org_dev_default"):
        record = _MEM_ORG_SETTINGS.get(org_id)
        if not record:
            return {
                "org_id": org_id,
                "retention_days": 30,
                "zero_data_retention": True,
                "slack_webhook_url": None,
                "custom_webhook_url": None,
                "updated_at": None,
            }
        return dict(record)

    async def _mem_upsert_org_settings_async(
        org_id="org_dev_default", retention_days=None, zero_data_retention=None,
        slack_webhook_url=None, custom_webhook_url=None,
    ):
        from datetime import datetime, timezone
        record = _MEM_ORG_SETTINGS.get(org_id) or {
            "org_id": org_id,
            "retention_days": 30,
            "zero_data_retention": True,
            "slack_webhook_url": None,
            "custom_webhook_url": None,
            "updated_at": None,
        }
        if retention_days is not None:
            record["retention_days"] = int(retention_days)
        if zero_data_retention is not None:
            record["zero_data_retention"] = bool(zero_data_retention)
        if slack_webhook_url is not None:
            record["slack_webhook_url"] = slack_webhook_url.strip() or None
        if custom_webhook_url is not None:
            record["custom_webhook_url"] = custom_webhook_url.strip() or None
        record["updated_at"] = datetime.now(timezone.utc).isoformat()
        _MEM_ORG_SETTINGS[org_id] = record
        return dict(record)

    async def _mem_get_notes_for_audio_cleanup_async():
        return [
            {
                "id": n["id"],
                "org_id": n["org_id"],
                "audio_public_id": n.get("audio_public_id", ""),
                "audio_path": n.get("audio_path", ""),
                "created_at": n.get("created_at"),
            }
            for n in _MEM_NOTES.values()
            if n.get("audio_public_id") or n.get("audio_path")
        ]

    async def _mem_clear_note_audio_async(note_id, org_id="org_dev_default"):
        n = _MEM_NOTES.get(note_id)
        if not n or n["org_id"] != org_id:
            return False
        n["audio_public_id"] = ""
        n["audio_path"] = ""
        return True

    async def _mem_add_note_to_vector_db_async(
        note_id, title, transcript, created_at, summary="", utterances=None,
        org_id="org_dev_default", user_id="user_dev_default"
    ):
        doc = f"{title}\n{summary}\n{transcript}".strip()
        _MEM_VECTORS[note_id] = {
            "id": note_id, "org_id": org_id, "user_id": user_id, "note_id": note_id,
            "doc_type": "note", "note_title": title, "summary": summary or "",
            "speaker": "Speaker 1", "start_time": 0.0, "end_time": 0.0,
            "content": doc, "embedding": _vs_mod.create_embedding(doc), "created_at": created_at,
        }
        for idx, u in enumerate(utterances or []):
            utt_id = f"utt_{note_id}_{idx}"
            txt = u.get("text", "")
            _MEM_VECTORS[utt_id] = {
                "id": utt_id, "org_id": org_id, "user_id": user_id, "note_id": note_id,
                "doc_type": "utterance", "note_title": title, "summary": summary or "",
                "speaker": u.get("speaker", "Speaker 1"), "start_time": float(u.get("start", 0.0)),
                "end_time": float(u.get("end", 0.0)), "content": txt,
                "embedding": _vs_mod.create_embedding(txt), "created_at": created_at,
            }

    async def _mem_semantic_search_async(query, limit=5, org_id="org_dev_default"):
        qvec = _vs_mod.create_embedding(query)
        rows = [v for v in _MEM_VECTORS.values() if v["org_id"] == org_id and v["doc_type"] == "note"]
        rows.sort(key=lambda r: _cosine_dist(qvec, r["embedding"]))
        return [
            {
                "id": r["note_id"], "transcript": r["content"],
                "metadata": {"title": r["note_title"], "created_at": r["created_at"], "summary": r["summary"]},
                "distance": _cosine_dist(qvec, r["embedding"]),
            }
            for r in rows[:limit]
        ]

    async def _mem_search_utterances_async(query, limit=6, org_id="org_dev_default"):
        qvec = _vs_mod.create_embedding(query)
        rows = [v for v in _MEM_VECTORS.values() if v["org_id"] == org_id and v["doc_type"] == "utterance"]
        rows.sort(key=lambda r: _cosine_dist(qvec, r["embedding"]))
        return [
            {
                "note_id": r["note_id"], "note_title": r["note_title"], "created_at": r["created_at"],
                "speaker": r["speaker"], "start_time": r["start_time"], "end_time": r["end_time"],
                "text": r["content"], "distance": _cosine_dist(qvec, r["embedding"]),
            }
            for r in rows[:limit]
        ]

    async def _mem_delete_note_from_vector_db_async(note_id, org_id="org_dev_default"):
        for k in [k for k, v in _MEM_VECTORS.items() if v["org_id"] == org_id and (v["note_id"] == note_id or v["id"] == note_id)]:
            del _MEM_VECTORS[k]

    _db_mod.init_db_async = _mem_init_db_async
    _db_mod.save_note_async = _mem_save_note_async
    _db_mod.create_pending_note_async = _mem_create_pending_note_async
    _db_mod.update_note_status_async = _mem_update_note_status_async
    _db_mod.get_note_status_async = _mem_get_note_status_async
    _db_mod.get_all_notes_async = _mem_get_all_notes_async
    _db_mod.get_note_by_id_async = _mem_get_note_by_id_async
    _db_mod.delete_note_async = _mem_delete_note_async
    _db_mod.get_commitments_async = _mem_get_commitments_async
    _db_mod.get_pending_commitments_async = _mem_get_pending_commitments_async
    _db_mod.update_commitment_status_async = _mem_update_commitment_status_async
    _db_mod.save_intelligence_alerts_async = _mem_save_intelligence_alerts_async
    _db_mod.get_intelligence_alerts_async = _mem_get_intelligence_alerts_async
    _db_mod.update_alert_status_async = _mem_update_alert_status_async
    _db_mod.update_note_speaker_map_async = _mem_update_note_speaker_map_async
    _db_mod.get_commitment_by_id_async = _mem_get_commitment_by_id_async
    _db_mod.update_commitment_verification_async = _mem_update_commitment_verification_async
    _db_mod.create_share_link_async = _mem_create_share_link_async
    _db_mod.get_share_link_by_token_async = _mem_get_share_link_by_token_async
    _db_mod.revoke_share_links_for_note_async = _mem_revoke_share_links_for_note_async
    _db_mod.get_org_settings_async = _mem_get_org_settings_async
    _db_mod.upsert_org_settings_async = _mem_upsert_org_settings_async
    _db_mod.get_notes_for_audio_cleanup_async = _mem_get_notes_for_audio_cleanup_async
    _db_mod.has_active_share_link_async = _mem_has_active_share_link_async
    _db_mod.clear_note_audio_async = _mem_clear_note_audio_async

    _vs_mod.add_note_to_vector_db_async = _mem_add_note_to_vector_db_async
    _vs_mod.semantic_search_async = _mem_semantic_search_async
    _vs_mod.search_utterances_async = _mem_search_utterances_async
    _vs_mod.delete_note_from_vector_db_async = _mem_delete_note_from_vector_db_async

    _main_mod.init_db_async = _mem_init_db_async
    _main_mod.save_note_async = _mem_save_note_async
    _main_mod.create_pending_note_async = _mem_create_pending_note_async
    _main_mod.update_note_status_async = _mem_update_note_status_async
    _main_mod.get_note_status_async = _mem_get_note_status_async
    _main_mod.get_note_by_id_async = _mem_get_note_by_id_async
    _main_mod.get_all_notes_async = _mem_get_all_notes_async
    _main_mod.delete_note_async = _mem_delete_note_async
    _main_mod.get_commitments_async = _mem_get_commitments_async
    _main_mod.get_pending_commitments_async = _mem_get_pending_commitments_async
    _main_mod.update_commitment_status_async = _mem_update_commitment_status_async
    _main_mod.save_intelligence_alerts_async = _mem_save_intelligence_alerts_async
    _main_mod.get_intelligence_alerts_async = _mem_get_intelligence_alerts_async
    _main_mod.update_alert_status_async = _mem_update_alert_status_async
    _main_mod.update_note_speaker_map_async = _mem_update_note_speaker_map_async
    _main_mod.get_commitment_by_id_async = _mem_get_commitment_by_id_async
    _main_mod.update_commitment_verification_async = _mem_update_commitment_verification_async
    _main_mod.create_share_link_async = _mem_create_share_link_async
    _main_mod.get_share_link_by_token_async = _mem_get_share_link_by_token_async
    _main_mod.revoke_share_links_for_note_async = _mem_revoke_share_links_for_note_async
    _main_mod.get_org_settings_async = _mem_get_org_settings_async
    _main_mod.upsert_org_settings_async = _mem_upsert_org_settings_async
    _main_mod.add_note_to_vector_db_async = _mem_add_note_to_vector_db_async
    _main_mod.semantic_search_async = _mem_semantic_search_async
    _main_mod.delete_note_from_vector_db_async = _mem_delete_note_from_vector_db_async

    _worker_mod.get_org_settings_async = _mem_get_org_settings_async
    _worker_mod.get_notes_for_audio_cleanup_async = _mem_get_notes_for_audio_cleanup_async
    _worker_mod.has_active_share_link_async = _mem_has_active_share_link_async
    _worker_mod.clear_note_audio_async = _mem_clear_note_audio_async

init_db()
client = TestClient(app)


def _fake_local_upload(raw_bytes, org_id, note_id, ext):
    """Deterministic local upload used by legacy sync tests (no Cloudinary network)."""
    dest = Path(tempfile.mkdtemp(prefix="vocalis_test_audio_")) / f"{note_id}.{ext}"
    dest.write_bytes(raw_bytes)
    return "", str(dest)


def _delete_note(note_id):
    """Deletes a note while keeping Cloudinary network calls out of unit tests."""
    with patch("backend.storage_cloudinary.delete_audio_object", return_value=True):
        return client.delete(f"/api/notes/{note_id}")


def _signed_upload_payload(note_id, org_id="org_dev_default"):
    return {
        "upload_url": "https://api.cloudinary.com/v1_1/test_cloud/video/upload",
        "signature": "test_signature",
        "timestamp": 1700000000,
        "api_key": "test_api_key",
        "cloud_name": "test_cloud",
        "folder": f"vocalis/{org_id}",
        "public_id": str(note_id),
        "effective_public_id": f"vocalis/{org_id}/{note_id}",
        "resource_type": "video",
        "local_fallback": False,
        "note_id": str(note_id),
        "org_id": org_id,
        "status": "uploading",
        "audio_public_id": f"vocalis/{org_id}/{note_id}",
    }


# 1. Health endpoint returns 200 OK
def test_health_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data.get("status") == "healthy"
    assert data.get("version") == "4.0"
    assert "features" in data
    assert any("Deepgram" in f for f in data["features"])
    assert any("pgvector" in f for f in data["features"])


# 2. Invalid file types or >100MB rejected (415 / 413)
def test_transcribe_invalid_file_and_oversized():
    text_file = ("notes.txt", b"this is not audio", "text/plain")
    res_invalid_type = client.post("/api/transcribe", files={"file": text_file})
    assert res_invalid_type.status_code == 415
    assert "Unsupported audio format" in res_invalid_type.json().get("detail", "")

    with patch("backend.main.MAX_AUDIO_SIZE", 50):
        oversized_file = ("oversized.wav", b"x" * 60, "audio/wav")
        res_oversized = client.post("/api/transcribe", files={"file": oversized_file})
        assert res_oversized.status_code == 413
        assert "Audio file is too large" in res_oversized.json().get("detail", "")


# 3. Mocked Deepgram diarization parses Speaker 1/Speaker 2 and timestamps
def test_transcribe_mocked_deepgram_diarization():
    mock_transcription = {
        "transcript": "Hello team, let's review the release. Alice will deploy the service tomorrow.",
        "deepgram_summary": "Release review and deployment discussion.",
        "utterances": [
            {"speaker": "Speaker 1", "start": 0.5, "end": 3.2, "text": "Hello team, let's review the release."},
            {"speaker": "Speaker 2", "start": 3.5, "end": 7.0, "text": "Alice will deploy the service tomorrow."},
        ],
    }

    with patch("backend.main.transcribe_audio", return_value=mock_transcription):
        fake_wav = ("meeting.wav", b"RIFFfakeaudioheaderandbytes", "audio/wav")
        response = client.post("/api/transcribe", files={"file": fake_wav})
        assert response.status_code == 200
        data = response.json()
        assert len(data.get("utterances", [])) == 2
        assert data["utterances"][0]["speaker"] == "Speaker 1"
        assert data["utterances"][1]["speaker"] == "Speaker 2"


# 4. Note save stores metadata, audio, pgvector chunks, and commitments
def test_note_save_stores_metadata_audio_and_commitments():
    fake_audio_bytes = b"RIFF-test-audio-bytes-for-unit-test"
    b64_audio = base64.b64encode(fake_audio_bytes).decode("utf-8")

    payload = {
        "title": "Q3 Planning Session",
        "transcript": "Speaker 1: Alice will build the Docker container by Friday. Speaker 2: We agreed to use PostgreSQL.",
        "summary": "Q3 planning regarding Docker containerization and PostgreSQL.",
        "utterances": [
            {"speaker": "Speaker 1", "start": 1.5, "end": 4.5, "text": "Alice will build the Docker container by Friday."},
            {"speaker": "Speaker 2", "start": 4.8, "end": 8.0, "text": "We agreed to use PostgreSQL."},
        ],
        "commitments": [
            {
                "owner": "Alice",
                "commitment_text": "Build the Docker container by Friday",
                "item_type": "commitment",
                "deadline": "Friday",
                "status": "pending",
                "speaker": "Speaker 1",
                "start_time": 1.5,
            },
            {
                "owner": "Team",
                "commitment_text": "Use PostgreSQL as database",
                "item_type": "decision",
                "deadline": "No deadline",
                "status": "fulfilled",
                "speaker": "Speaker 2",
                "start_time": 4.8,
            },
        ],
        "audio_base64": b64_audio,
        "audio_ext": "wav",
    }

    with patch("backend.main.upload_audio_bytes", side_effect=_fake_local_upload):
        response = client.post("/api/notes", json=payload)
    assert response.status_code == 200
    res_data = response.json()

    note_id = res_data.get("note_id")
    audio_path = res_data.get("audio_path")
    assert note_id is not None
    assert audio_path and os.path.exists(audio_path)

    commitments = get_commitments()
    alice_item = next((c for c in commitments if c.get("note_id") == note_id and c.get("owner") == "Alice"), None)
    assert alice_item is not None
    assert alice_item["status"] == "pending"
    assert alice_item["item_type"] == "commitment"

    client.delete(f"/api/notes/{note_id}")


# 5. Follow-up meeting automatically fulfills prior pending commitments
def test_followup_meeting_auto_fulfills_prior_commitments():
    meeting_1 = {
        "title": "Project Kickoff",
        "transcript": "Bob will configure GitHub Actions CI by Monday.",
        "summary": "Kickoff meeting",
        "utterances": [
            {"speaker": "Speaker 1", "start": 0.0, "end": 3.0, "text": "Bob will configure GitHub Actions CI by Monday."}
        ],
        "commitments": [
            {
                "owner": "Bob",
                "commitment_text": "Configure GitHub Actions CI by Monday",
                "item_type": "commitment",
                "deadline": "Monday",
                "status": "pending",
                "speaker": "Speaker 1",
                "start_time": 0.0,
            }
        ],
    }

    res_1 = client.post("/api/notes", json=meeting_1)
    assert res_1.status_code == 200
    note_1_id = res_1.json()["note_id"]

    pending_before = [c for c in get_commitments(status="pending") if c["note_id"] == note_1_id]
    assert len(pending_before) == 1
    bob_cid = pending_before[0]["id"]

    meeting_2 = {
        "title": "Follow-up Standup",
        "transcript": "Bob: I have finished setting up GitHub Actions CI.",
        "summary": "Follow-up standup confirming CI setup.",
        "utterances": [
            {"speaker": "Speaker 1", "start": 0.5, "end": 3.0, "text": "I have finished setting up GitHub Actions CI."}
        ],
        "fulfilled_commitment_ids": [bob_cid],
    }

    res_2 = client.post("/api/notes", json=meeting_2)
    assert res_2.status_code == 200
    note_2_id = res_2.json()["note_id"]

    commitments_after = get_commitments()
    bob_updated = next((c for c in commitments_after if c["id"] == bob_cid), None)
    assert bob_updated is not None
    assert bob_updated["status"] == "fulfilled"

    client.delete(f"/api/notes/{note_1_id}")
    client.delete(f"/api/notes/{note_2_id}")


# 6. /api/memory/ask returns grounded answers with timestamp citations
def test_cross_meeting_memory_rag():
    note_payload = {
        "title": "Architecture Review",
        "transcript": "Speaker 1: We decided to deploy using Docker containers on Streamlit Cloud.",
        "summary": "Architecture review for container deployment.",
        "utterances": [
            {
                "speaker": "Speaker 1",
                "start": 12.4,
                "end": 18.2,
                "text": "We decided to deploy using Docker containers on Streamlit Cloud.",
            }
        ],
    }
    save_res = client.post("/api/notes", json=note_payload)
    assert save_res.status_code == 200
    note_id = save_res.json()["note_id"]

    rag_res = client.post("/api/memory/ask", json={"question": "How did we decide to deploy?", "top_k": 3})
    assert rag_res.status_code == 200
    data = rag_res.json()

    assert "answer" in data and len(data["answer"]) > 0
    assert "sources" in data and len(data["sources"]) > 0
    top_source = data["sources"][0]
    assert "speaker" in top_source
    assert "start_time" in top_source
    assert "note_title" in top_source

    client.delete(f"/api/notes/{note_id}")


# 7. DELETE /api/notes/{id} deletes DB rows, commitments, pgvector embeddings, and audio file
def test_delete_note_zero_orphan_cleanup():
    fake_audio = b"dummy-audio-bytes-for-deletion-test"
    b64_audio = base64.b64encode(fake_audio).decode("utf-8")

    note_data = {
        "title": "Ephemeral Test Meeting",
        "transcript": "Speaker 1: Temporary task to verify zero-orphan cleanup.",
        "summary": "Ephemeral meeting.",
        "utterances": [
            {"speaker": "Speaker 1", "start": 0.0, "end": 2.0, "text": "Temporary task to verify zero-orphan cleanup."}
        ],
        "commitments": [
            {
                "owner": "Tester",
                "commitment_text": "Verify zero-orphan cleanup",
                "item_type": "commitment",
                "deadline": "Today",
                "status": "pending",
                "speaker": "Speaker 1",
                "start_time": 0.0,
            }
        ],
        "audio_base64": b64_audio,
        "audio_ext": "wav",
    }

    with patch("backend.main.upload_audio_bytes", side_effect=_fake_local_upload):
        save_res = client.post("/api/notes", json=note_data)
    assert save_res.status_code == 200
    res_data = save_res.json()
    note_id = res_data["note_id"]
    audio_path = res_data["audio_path"]

    assert os.path.exists(audio_path)
    assert get_note_by_id(note_id) is not None
    assert any(c["note_id"] == note_id for c in get_commitments())

    del_res = client.delete(f"/api/notes/{note_id}")
    assert del_res.status_code == 200

    assert not os.path.exists(audio_path)
    assert get_note_by_id(note_id) is None
    assert not any(c["note_id"] == note_id for c in get_commitments())


# 8. Contradiction detection generates alert with two-point audio provenance
def test_contradiction_detection_generates_alert_with_provenance():
    meeting_1 = {
        "title": "Q4 Budget Planning",
        "transcript": "Speaker 1: We decided the project budget is 50,000.",
        "summary": "Budget set to 50,000.",
        "utterances": [
            {"speaker": "Speaker 1", "start": 5.0, "end": 9.0, "text": "We decided the project budget is 50,000."}
        ],
        "commitments": [
            {
                "owner": "Team",
                "commitment_text": "Project budget is 50,000",
                "item_type": "decision",
                "speaker": "Speaker 1",
                "start_time": 5.0,
            }
        ],
    }
    res1 = client.post("/api/notes", json=meeting_1)
    assert res1.status_code == 200
    note_1_id = res1.json()["note_id"]

    meeting_2 = {
        "title": "Q4 Budget Revision",
        "transcript": "Speaker 2: We decided to change the project budget to 80,000.",
        "summary": "Budget revised to 80,000.",
        "utterances": [
            {"speaker": "Speaker 2", "start": 12.0, "end": 16.5, "text": "We decided to change the project budget to 80,000."}
        ],
        "commitments": [
            {
                "owner": "Team",
                "commitment_text": "Change project budget to 80,000",
                "item_type": "decision",
                "speaker": "Speaker 2",
                "start_time": 12.0,
            }
        ],
    }
    res2 = client.post("/api/notes", json=meeting_2)
    assert res2.status_code == 200
    note_2_id = res2.json()["note_id"]

    alerts_res = client.get("/api/intelligence/alerts")
    assert alerts_res.status_code == 200
    alerts = alerts_res.json()

    matching_alert = next(
        (a for a in alerts if a.get("old_note_id") == note_1_id and a.get("new_note_id") == note_2_id),
        None,
    )
    assert matching_alert is not None
    assert matching_alert.get("alert_type") in ["contradiction", "decision_reversal"]
    assert matching_alert.get("severity") == "high"
    assert matching_alert.get("old_start_time") == 5.0
    assert matching_alert.get("new_start_time") == 12.0

    client.delete(f"/api/notes/{note_1_id}")
    client.delete(f"/api/notes/{note_2_id}")


# 9. DELETE /api/notes/{id} deletes linked intelligence alerts (Zero-Orphan Storage)
def test_delete_note_removes_linked_intelligence_alerts():
    note_a = {
        "title": "Database Choice 1",
        "transcript": "Speaker 1: We decided to adopt PostgreSQL.",
        "utterances": [{"speaker": "Speaker 1", "start": 2.0, "end": 5.0, "text": "We decided to adopt PostgreSQL."}],
        "commitments": [{"owner": "Team", "commitment_text": "Adopt PostgreSQL", "item_type": "decision", "speaker": "Speaker 1", "start_time": 2.0}],
    }
    res_a = client.post("/api/notes", json=note_a)
    assert res_a.status_code == 200
    note_a_id = res_a.json()["note_id"]

    note_b = {
        "title": "Database Choice 2",
        "transcript": "Speaker 2: We decided not to use PostgreSQL and switch to MongoDB.",
        "utterances": [{"speaker": "Speaker 2", "start": 8.0, "end": 12.0, "text": "We decided not to use PostgreSQL and switch to MongoDB."}],
        "commitments": [{"owner": "Team", "commitment_text": "Switch from PostgreSQL to MongoDB", "item_type": "decision", "speaker": "Speaker 2", "start_time": 8.0}],
    }
    res_b = client.post("/api/notes", json=note_b)
    assert res_b.status_code == 200
    note_b_id = res_b.json()["note_id"]

    alerts_before = get_intelligence_alerts(note_id=note_a_id)
    assert len(alerts_before) >= 1

    del_res = client.delete(f"/api/notes/{note_a_id}")
    assert del_res.status_code == 200

    alerts_after = get_intelligence_alerts(note_id=note_a_id)
    assert len(alerts_after) == 0

    client.delete(f"/api/notes/{note_b_id}")


# 10. Multi-Tenant org_id Isolation: Org A cannot read, search, or delete Org B's notes or vectors
def test_multi_tenant_org_isolation():
    org_a = f"org_alpha_{uuid4().hex[:8]}"
    org_b = f"org_beta_{uuid4().hex[:8]}"
    current_tenant = {"org_id": org_b, "user_id": "user_beta_1"}

    async def _override_tenant():
        return current_tenant["org_id"], current_tenant["user_id"]

    app.dependency_overrides[get_current_tenant] = _override_tenant
    try:
        # Org B creates a confidential note + commitment + pgvector embedding
        org_b_note = {
            "title": "Org Beta Secret Merger",
            "transcript": "Speaker 1: Project Zephyr acquisition price is 90 million.",
            "summary": "Confidential Project Zephyr merger.",
            "utterances": [
                {"speaker": "Speaker 1", "start": 3.0, "end": 7.0, "text": "Project Zephyr acquisition price is 90 million."}
            ],
            "commitments": [
                {
                    "owner": "Beta CEO",
                    "commitment_text": "Finalize Project Zephyr acquisition",
                    "item_type": "commitment",
                    "deadline": "Friday",
                    "status": "pending",
                    "speaker": "Speaker 1",
                    "start_time": 3.0,
                }
            ],
        }
        res_b = client.post("/api/notes", json=org_b_note)
        assert res_b.status_code == 200
        note_b_id = res_b.json()["note_id"]
        assert res_b.json()["org_id"] == org_b

        # Switch active tenant to Org A
        current_tenant["org_id"] = org_a
        current_tenant["user_id"] = "user_alpha_1"

        # 1. Org A cannot list Org B's notes
        notes_a = client.get("/api/notes").json()
        assert all(n["id"] != note_b_id for n in notes_a)

        # 2. Org A cannot see Org B's commitments
        commitments_a = client.get("/api/commitments").json()
        assert all(c["note_id"] != note_b_id for c in commitments_a)

        # 3. Org A cannot semantically search Org B's pgvector notes
        search_a = client.get("/api/search", params={"query": "Project Zephyr acquisition"}).json()
        assert all(m["id"] != note_b_id for m in search_a)

        # 4. Org A cannot retrieve Org B's utterances via Cross-Meeting RAG
        rag_a = client.post("/api/memory/ask", json={"question": "What is the Project Zephyr acquisition price?", "top_k": 5}).json()
        assert all(s["note_id"] != note_b_id for s in rag_a.get("sources", []))

        # 5. Org A cannot delete Org B's note (must return 404)
        del_by_a = client.delete(f"/api/notes/{note_b_id}")
        assert del_by_a.status_code == 404

        # Switch back to Org B and verify Org B's note is still intact, then clean up
        current_tenant["org_id"] = org_b
        current_tenant["user_id"] = "user_beta_1"
        notes_b = client.get("/api/notes").json()
        assert any(n["id"] == note_b_id for n in notes_b)

        del_by_b = client.delete(f"/api/notes/{note_b_id}")
        assert del_by_b.status_code == 200
    finally:
        app.dependency_overrides.pop(get_current_tenant, None)


# 11. Clerk JWT Verification & DEV_BYPASS_AUTH=false Enforcement
def test_clerk_jwt_verification_and_personal_workspace_fallback():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    b2b_token = jwt.encode(
        {"sub": "user_clerk_123", "org_id": "org_clerk_999"},
        private_key,
        algorithm="RS256",
        headers={"kid": "test-kid"},
    )
    personal_token = jwt.encode(
        {"sub": "user_solo_456"},
        private_key,
        algorithm="RS256",
        headers={"kid": "test-kid"},
    )

    mock_signing_key = MagicMock()
    mock_signing_key.key = public_key
    mock_jwk_client = MagicMock()
    mock_jwk_client.get_signing_key_from_jwt.return_value = mock_signing_key

    with patch.dict(os.environ, {"DEV_BYPASS_AUTH": "false", "CLERK_JWKS_URL": "https://example.clerk.accounts.dev/.well-known/jwks.json"}):
        # Missing token must return 401 when DEV_BYPASS_AUTH=false
        unauth_res = client.get("/api/notes")
        assert unauth_res.status_code == 401

        with patch("backend.auth._get_jwk_client", return_value=mock_jwk_client):
            from backend.auth import resolve_tenant

            # B2B token extracts org_id and user_id
            org_id, user_id = resolve_tenant(f"Bearer {b2b_token}")
            assert org_id == "org_clerk_999"
            assert user_id == "user_clerk_123"

            # Personal workspace token falls back to user_id as org_id
            p_org, p_user = resolve_tenant(f"Bearer {personal_token}")
            assert p_org == "user_solo_456"
            assert p_user == "user_solo_456"


# ---------------------------------------------------------------------------
# Phase 2: Cloudinary signed uploads + Upstash Redis / ARQ async workers
# ---------------------------------------------------------------------------

# 12. Signed upload creates a pending note and returns Cloudinary signing params
def test_signed_upload_creates_pending_note():
    with patch(
        "backend.main.generate_signed_upload_params",
        side_effect=lambda org_id, note_id: _signed_upload_payload(note_id, org_id),
    ):
        response = client.post("/api/audio/signed-upload", json={"title": "Signed Upload Meeting"})

    assert response.status_code == 200
    data = response.json()
    assert data["note_id"]
    assert data["status"] == "uploading"
    assert data["resource_type"] == "video"
    assert data["folder"].startswith("vocalis/")
    assert data["audio_public_id"] == data["effective_public_id"]

    note_id = data["note_id"]
    try:
        status_res = client.get(f"/api/notes/{note_id}/status")
        assert status_res.status_code == 200
        assert status_res.json()["status"] == "uploading"
    finally:
        _delete_note(note_id)


# 13. /api/audio/process returns 202 immediately and enqueues the ARQ job
def test_async_process_returns_202_and_enqueues_job():
    with patch(
        "backend.main.generate_signed_upload_params",
        side_effect=lambda org_id, note_id: _signed_upload_payload(note_id, org_id),
    ):
        signed = client.post("/api/audio/signed-upload", json={"title": "Queued Meeting"})
    signed_data = signed.json()
    note_id = signed_data["note_id"]
    org_id = signed_data["org_id"]
    public_id = signed_data["audio_public_id"]

    enqueue = AsyncMock(return_value=True)
    try:
        with patch("backend.main.enqueue_meeting_processing", enqueue), patch(
            "backend.main.SYNC_PROCESSING", False
        ):
            response = client.post(
                "/api/audio/process",
                json={
                    "note_id": note_id,
                    "audio_public_id": public_id,
                    "audio_url": "https://res.cloudinary.com/test/audio.wav",
                    "title": "Queued Meeting",
                },
            )

        assert response.status_code == 202
        body = response.json()
        assert body["note_id"] == note_id
        assert body["status"] == "processing"
        assert body["mode"] == "async"
        enqueue.assert_awaited_once()
        args = enqueue.await_args.args
        assert args[0] == note_id
        assert args[1] == org_id
        assert args[3] == public_id
    finally:
        _delete_note(note_id)


# 14. Status polling transitions to ready and detail returns the playback URL
def test_note_status_ready_and_playback_url():
    from backend.database import update_note_status

    with patch(
        "backend.main.generate_signed_upload_params",
        side_effect=lambda org_id, note_id: _signed_upload_payload(note_id, org_id),
    ):
        signed = client.post("/api/audio/signed-upload", json={"title": "Ready Meeting"})
    signed_data = signed.json()
    note_id = signed_data["note_id"]
    org_id = signed_data["org_id"]
    public_id = signed_data["audio_public_id"]

    try:
        update_note_status(
            note_id,
            org_id=org_id,
            status="ready",
            audio_public_id=public_id,
        )

        with patch(
            "backend.main.get_audio_playback_url",
            return_value="https://res.cloudinary.com/test/video/upload/vocalis/ready.wav",
        ):
            status_res = client.get(f"/api/notes/{note_id}/status")
        assert status_res.status_code == 200
        status_body = status_res.json()
        assert status_body["status"] == "ready"
        assert status_body["audio_url"].startswith("https://res.cloudinary.com/")

        detail_res = client.get(f"/api/notes/{note_id}")
        assert detail_res.status_code == 200
        detail = detail_res.json()
        assert detail["id"] == note_id
        assert "audio_url" in detail
        assert detail["audio_public_id"] == public_id
    finally:
        _delete_note(note_id)


# 15. Tenant isolation: another org cannot enqueue or read a pending note
def test_async_process_enforces_org_isolation():
    with patch(
        "backend.main.generate_signed_upload_params",
        side_effect=lambda org_id, note_id: _signed_upload_payload(note_id, org_id),
    ):
        signed = client.post("/api/audio/signed-upload", json={"title": "Private Meeting"})
    signed_data = signed.json()
    note_id = signed_data["note_id"]

    other_org = f"org_other_{uuid4().hex[:8]}"

    async def _other_tenant():
        return other_org, "user_other"

    app.dependency_overrides[get_current_tenant] = _other_tenant
    try:
        with patch("backend.main.enqueue_meeting_processing", AsyncMock(return_value=True)):
            process_res = client.post(
                "/api/audio/process",
                json={"note_id": note_id, "audio_public_id": signed_data["audio_public_id"]},
            )
        assert process_res.status_code == 404

        status_res = client.get(f"/api/notes/{note_id}/status")
        assert status_res.status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_tenant, None)
        _delete_note(note_id)


# 16. Queue failure falls back to inline processing (still 202, never blocks the client)
def test_async_process_inline_fallback_when_queue_unavailable():
    with patch(
        "backend.main.generate_signed_upload_params",
        side_effect=lambda org_id, note_id: _signed_upload_payload(note_id, org_id),
    ):
        signed = client.post("/api/audio/signed-upload", json={"title": "Fallback Meeting"})
    signed_data = signed.json()
    note_id = signed_data["note_id"]

    try:
        with patch(
            "backend.main.enqueue_meeting_processing",
            AsyncMock(side_effect=RuntimeError("redis down")),
        ), patch(
            "backend.main.process_meeting_audio",
            AsyncMock(return_value={"status": "ready"}),
        ), patch("backend.main.SYNC_PROCESSING", False):
            response = client.post(
                "/api/audio/process",
                json={
                    "note_id": note_id,
                    "audio_public_id": signed_data["audio_public_id"],
                    "audio_url": "https://res.cloudinary.com/test/audio.wav",
                },
            )

        assert response.status_code == 202
        assert response.json()["mode"] == "inline_fallback"
    finally:
        _delete_note(note_id)


# 17. Worker marks the note ready after transcription, AI, and pgvector indexing
def test_worker_processes_audio_to_ready():
    from backend.worker import process_meeting_audio

    transcription = {
        "transcript": "Alice will deploy the service tomorrow.",
        "deepgram_summary": "Deployment plan.",
        "utterances": [
            {"speaker": "Speaker 1", "start": 0.0, "end": 2.0, "text": "Alice will deploy the service tomorrow."}
        ],
    }
    analysis = {
        "summary": "Deployment plan.",
        "commitments": [{"owner": "Alice", "commitment_text": "Deploy service", "item_type": "commitment"}],
        "fulfilled_commitment_ids": ["c1"],
    }
    status_update = AsyncMock(return_value=True)

    with patch(
        "backend.worker.get_note_status_async",
        AsyncMock(return_value={"id": "note-1", "org_id": "org-1", "title": "Worker Meeting", "created_at": "2026-01-01T00:00:00+00:00"}),
    ), patch("backend.worker.update_note_status_async", status_update), patch(
        "backend.worker._fetch_audio_bytes",
        AsyncMock(return_value=(b"audio-bytes", "audio/wav")),
    ), patch("backend.worker.transcribe_audio", return_value=transcription), patch(
        "backend.worker.get_pending_commitments_async", AsyncMock(return_value=[])
    ), patch("backend.worker.analyze_transcript", return_value=analysis), patch(
        "backend.worker.update_commitment_status_async", AsyncMock(return_value=True)
    ), patch("backend.worker.save_note_async", AsyncMock(return_value=None)), patch(
        "backend.worker.add_note_to_vector_db_async", AsyncMock(return_value=None)
    ), patch("backend.worker.get_commitments_async", AsyncMock(return_value=[])), patch(
        "backend.worker.detect_cross_meeting_intelligence", return_value=[]
    ), patch("backend.worker.save_intelligence_alerts_async", AsyncMock(return_value=[])):
        result = asyncio.run(
            process_meeting_audio(
                {},
                "note-1",
                "org-1",
                "user-1",
                "vocalis/org-1/note-1",
                "https://res.cloudinary.com/test/audio.wav",
            )
        )

    assert result["status"] == "ready"
    assert result["commitments"] == 1
    assert status_update.await_count >= 2
    final_kwargs = status_update.await_args.kwargs
    assert final_kwargs["status"] == "ready"
    assert final_kwargs["audio_public_id"] == "vocalis/org-1/note-1"


# 18. Worker marks the note failed with error_message when the pipeline raises
def test_worker_marks_failed_on_exception():
    from backend.worker import process_meeting_audio

    status_update = AsyncMock(return_value=True)

    with patch(
        "backend.worker.get_note_status_async",
        AsyncMock(return_value={"id": "note-fail", "org_id": "org-1", "title": "Failing Meeting", "created_at": "2026-01-01T00:00:00+00:00"}),
    ), patch("backend.worker.update_note_status_async", status_update), patch(
        "backend.worker._fetch_audio_bytes",
        AsyncMock(side_effect=RuntimeError("cloudinary download failed")),
    ):
        with pytest.raises(RuntimeError, match="cloudinary download failed"):
            asyncio.run(
                process_meeting_audio(
                    {},
                    "note-fail",
                    "org-1",
                    "user-1",
                    "vocalis/org-1/note-fail",
                    "https://res.cloudinary.com/test/missing.wav",
                )
            )

    failed_calls = [c for c in status_update.await_args_list if c.kwargs.get("status") == "failed"]
    assert failed_calls
    assert "cloudinary download failed" in failed_calls[-1].kwargs["error_message"]


# 19. Cloudinary signing uses api_sign_request with tenant-scoped folder/public_id
def test_cloudinary_signed_upload_signature():
    from backend import storage_cloudinary

    with patch.object(storage_cloudinary, "configure_cloudinary", return_value=True), patch.object(
        storage_cloudinary, "_get_cloudinary_creds", return_value=("test_cloud", "test_key", "test_secret")
    ), patch.object(
        storage_cloudinary.cloudinary.utils, "api_sign_request", return_value="signed_value"
    ) as signer:
        params = storage_cloudinary.generate_signed_upload_params("org-42", "note-42")

    assert params["upload_url"] == "https://api.cloudinary.com/v1_1/test_cloud/video/upload"
    assert params["folder"] == "vocalis/org-42"
    assert params["public_id"] == "note-42"
    assert params["effective_public_id"] == "vocalis/org-42/note-42"
    assert params["signature"] == "signed_value"
    assert params["resource_type"] == "video"
    assert params["local_fallback"] is False
    signed_payload, secret = signer.call_args.args
    assert signed_payload["folder"] == "vocalis/org-42"
    assert signed_payload["public_id"] == "note-42"
    assert secret == "test_secret"


# 20. Cloudinary delete_audio_object guarantees zero-orphan cleanup (and local fallback)
def test_cloudinary_delete_audio_object_zero_orphan():
    from backend import storage_cloudinary

    with patch.object(storage_cloudinary, "configure_cloudinary", return_value=True), patch.object(
        storage_cloudinary.cloudinary.uploader, "destroy", return_value={"result": "ok"}
    ) as destroy:
        assert storage_cloudinary.delete_audio_object("vocalis/org-42/note-42") is True

    destroy.assert_called_once_with(
        "vocalis/org-42/note-42", resource_type="video", invalidate=True
    )

    local_file = Path(tempfile.mkdtemp(prefix="vocalis_delete_")) / "orphan.wav"
    local_file.write_bytes(b"orphan")
    assert storage_cloudinary.delete_audio_object(str(local_file)) is True
    assert not local_file.exists()


# 21. Local fallback keeps unit tests offline when Cloudinary keys are absent
def test_cloudinary_local_fallback():
    from backend import storage_cloudinary

    with patch.object(storage_cloudinary, "configure_cloudinary", return_value=False):
        params = storage_cloudinary.generate_signed_upload_params("org-42", "note-42")

    assert params["local_fallback"] is True
    assert params["upload_url"] == ""
    assert params["effective_public_id"] == "vocalis/org-42/note-42"


# ---------------------------------------------------------------------------
# Phase 3A: B2B/B2B2C safeguards & endpoints
# ---------------------------------------------------------------------------

def _fake_cloudinary_upload(raw_bytes, org_id, note_id, ext):
    """Deterministic Cloudinary upload stub that returns a tenant public_id."""
    public_id = f"vocalis/{org_id}/{note_id}"
    return public_id, f"https://res.cloudinary.com/demo/video/upload/{public_id}"


def _phase3a_note_payload(title="Phase 3A Meeting"):
    return {
        "title": title,
        "transcript": "Speaker 1: We decided to approve the client proposal.",
        "summary": "Client proposal approved.",
        "utterances": [
            {
                "speaker": "Speaker 1",
                "start": 5.0,
                "end": 15.0,
                "text": "We decided to approve the client proposal.",
            }
        ],
        "commitments": [
            {
                "owner": "Team",
                "commitment_text": "Approve the client proposal",
                "item_type": "decision",
                "speaker": "Speaker 1",
                "start_time": 5.0,
            }
        ],
    }


def _create_phase3a_note(title="Phase 3A Meeting", with_audio=False):
    payload = _phase3a_note_payload(title)
    if with_audio:
        payload["audio_base64"] = base64.b64encode(b"RIFF-phase3a-audio").decode("utf-8")
        payload["audio_ext"] = "wav"
        with patch("backend.main.upload_audio_bytes", side_effect=_fake_cloudinary_upload):
            response = client.post("/api/notes", json=payload)
    else:
        response = client.post("/api/notes", json=payload)
    assert response.status_code == 200, response.text
    return response.json()["note_id"]


# 22. CORS explicitly allows the upcoming Next.js dev origins
def test_cors_allows_nextjs_dev_origins():
    for origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
        response = client.options(
            "/api/notes",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert response.status_code == 200
        assert response.headers.get("access-control-allow-origin") == origin


# 23. PATCH /api/notes/{id}/speakers stores resolved names and is org-scoped
def test_patch_note_speakers_resolves_names_and_is_org_scoped():
    note_id = _create_phase3a_note("Speaker Resolution")
    try:
        res = client.patch(
            f"/api/notes/{note_id}/speakers",
            json={"speaker_map": {"Speaker 1": "Alice", "Speaker 2": "Bob"}},
        )
        assert res.status_code == 200
        assert res.json()["speaker_map"] == {"Speaker 1": "Alice", "Speaker 2": "Bob"}

        detail = client.get(f"/api/notes/{note_id}").json()
        assert detail["speaker_map"] == {"Speaker 1": "Alice", "Speaker 2": "Bob"}

        other_org = f"org_speakers_{uuid4().hex[:8]}"

        async def _other_tenant():
            return other_org, "user_other"

        app.dependency_overrides[get_current_tenant] = _other_tenant
        try:
            denied = client.patch(
                f"/api/notes/{note_id}/speakers",
                json={"speaker_map": {"Speaker 1": "Mallory"}},
            )
            assert denied.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_tenant, None)
    finally:
        client.delete(f"/api/notes/{note_id}")


# 24. PATCH /api/commitments/{id}/verify toggles the human verification stamp
def test_commitment_verification_toggle_stamps_clerk_user_id():
    note_id = _create_phase3a_note("Decision Verification")
    try:
        commitment = next(c for c in get_commitments() if c["note_id"] == note_id)

        res = client.patch(f"/api/commitments/{commitment['id']}/verify")
        assert res.status_code == 200
        assert res.json()["verified"] is True
        assert res.json()["verified_by"] == "user_dev_default"

        stored = next(c for c in get_commitments() if c["id"] == commitment["id"])
        assert stored["verified"] is True
        assert stored["verified_by"] == "user_dev_default"

        toggle_off = client.patch(
            f"/api/commitments/{commitment['id']}/verify", json={"verified": False}
        )
        assert toggle_off.status_code == 200
        assert toggle_off.json()["verified"] is False
        assert toggle_off.json()["verified_by"] is None

        missing = client.patch("/api/commitments/does-not-exist/verify")
        assert missing.status_code == 404
    finally:
        client.delete(f"/api/notes/{note_id}")


# 25. org:member is blocked from all admin-only mutations
def test_org_member_forbidden_from_admin_actions():
    note_id = _create_phase3a_note("Admin Guard")
    try:
        admin_share = client.post(f"/api/notes/{note_id}/share", json={"hide_transcript": True})
        assert admin_share.status_code == 200

        async def _member_role():
            return "org:member"

        app.dependency_overrides[get_current_org_role] = _member_role
        try:
            assert client.delete(f"/api/notes/{note_id}").status_code == 403
            assert client.post(f"/api/notes/{note_id}/share", json={}).status_code == 403
            assert client.delete(f"/api/notes/{note_id}/share").status_code == 403
            assert client.get("/api/org/settings").status_code == 403
            assert (
                client.put("/api/org/settings", json={"retention_days": 7}).status_code == 403
            )
        finally:
            app.dependency_overrides.pop(get_current_org_role, None)

        # Admins retain access.
        assert client.delete(f"/api/notes/{note_id}/share").status_code == 200
        assert client.delete(f"/api/notes/{note_id}").status_code == 200
    finally:
        client.delete(f"/api/notes/{note_id}")


# 26. hide_transcript=true exposes only trimmed clips for verified decisions
def test_share_link_hide_transcript_returns_only_trimmed_clips():
    note_id = _create_phase3a_note("Trimmed Share", with_audio=True)
    try:
        assert (
            client.patch(
                f"/api/notes/{note_id}/speakers",
                json={"speaker_map": {"Speaker 1": "Alice"}},
            ).status_code
            == 200
        )
        commitment = next(c for c in get_commitments() if c["note_id"] == note_id)
        assert client.patch(f"/api/commitments/{commitment['id']}/verify").status_code == 200

        share = client.post(
            f"/api/notes/{note_id}/share",
            json={"hide_transcript": True, "expires_in_days": 7},
        )
        assert share.status_code == 200
        token = share.json()["token"]
        assert share.json()["hide_transcript"] is True

        public = client.get(f"/api/public/share/{token}")
        assert public.status_code == 200
        body = public.json()

        assert body["hide_transcript"] is True
        assert body["speaker_map"] == {"Speaker 1": "Alice"}
        assert body["decisions"][0]["speaker_name"] == "Alice"

        # Full recording identifiers/URLs and the transcript must not leak.
        assert "audio_public_id" not in body["audio"]
        assert "audio_url" not in body["audio"]
        assert "transcript" not in body

        clips = body["audio"]["clips"]
        assert len(clips) == 1
        assert clips[0]["commitment_id"] == commitment["id"]
        assert "so_5" in clips[0]["url"]
        assert "eo_15" in clips[0]["url"]
        assert "vocalis/" in clips[0]["url"]
    finally:
        client.delete(f"/api/notes/{note_id}")


# 27. Share links can be revoked, expire, and reject unknown tokens
def test_share_link_revocation_expiry_and_unknown_token():
    note_id = _create_phase3a_note("Share Lifecycle", with_audio=True)
    try:
        commitment = next(c for c in get_commitments() if c["note_id"] == note_id)
        client.patch(f"/api/commitments/{commitment['id']}/verify")

        visible_share = client.post(
            f"/api/notes/{note_id}/share", json={"hide_transcript": False}
        )
        visible_token = visible_share.json()["token"]

        public = client.get(f"/api/public/share/{visible_token}")
        assert public.status_code == 200
        body = public.json()
        assert body["audio"]["hide_transcript"] is False
        assert body["audio"]["audio_public_id"].startswith("vocalis/")
        assert "transcript" in body

        revoke = client.delete(f"/api/notes/{note_id}/share")
        assert revoke.status_code == 200
        assert revoke.json()["revoked"] >= 1
        assert client.get(f"/api/public/share/{visible_token}").status_code == 410

        expired_share = client.post(
            f"/api/notes/{note_id}/share",
            json={"expires_at": "2000-01-01T00:00:00+00:00"},
        )
        expired_token = expired_share.json()["token"]
        assert client.get(f"/api/public/share/{expired_token}").status_code == 410

        assert client.get("/api/public/share/unknown-token").status_code == 404
    finally:
        client.delete(f"/api/notes/{note_id}")


# 28. Org privacy settings default, update, and validate retention_days
def test_org_settings_get_and_update():
    org_id = f"org_settings_{uuid4().hex[:8]}"

    async def _tenant():
        return org_id, "user_org_admin"

    app.dependency_overrides[get_current_tenant] = _tenant
    try:
        defaults = client.get("/api/org/settings")
        assert defaults.status_code == 200
        assert defaults.json()["retention_days"] == 30
        assert defaults.json()["zero_data_retention"] is True

        updated = client.put(
            "/api/org/settings",
            json={
                "retention_days": 7,
                "zero_data_retention": False,
                "slack_webhook_url": "https://hooks.slack.com/services/test",
                "custom_webhook_url": "https://example.com/hooks/meetings",
            },
        )
        assert updated.status_code == 200
        assert updated.json()["retention_days"] == 7
        assert updated.json()["zero_data_retention"] is False
        assert updated.json()["slack_webhook_url"] == "https://hooks.slack.com/services/test"
        assert updated.json()["custom_webhook_url"] == "https://example.com/hooks/meetings"

        fetched = client.get("/api/org/settings").json()
        assert fetched["retention_days"] == 7
        assert fetched["zero_data_retention"] is False
        assert fetched["slack_webhook_url"] == "https://hooks.slack.com/services/test"
        assert fetched["custom_webhook_url"] == "https://example.com/hooks/meetings"

        invalid = client.put("/api/org/settings", json={"retention_days": 0})
        assert invalid.status_code == 400

        invalid_webhook = client.put(
            "/api/org/settings", json={"slack_webhook_url": "not-a-url"}
        )
        assert invalid_webhook.status_code == 400
    finally:
        app.dependency_overrides.pop(get_current_tenant, None)


# 29. Worker forwards the org zero_data_retention flag as Deepgram mip_opt_out
def test_worker_passes_mip_opt_out_from_org_settings():
    from backend.worker import process_meeting_audio

    transcription = {
        "transcript": "Alice will deploy the service tomorrow.",
        "deepgram_summary": "Deployment plan.",
        "utterances": [
            {"speaker": "Speaker 1", "start": 0.0, "end": 2.0, "text": "Alice will deploy the service tomorrow."}
        ],
    }
    analysis = {"summary": "Deployment plan.", "commitments": [], "fulfilled_commitment_ids": []}
    transcribe = MagicMock(return_value=transcription)

    with patch(
        "backend.worker.get_note_status_async",
        AsyncMock(return_value={"id": "note-zdr", "org_id": "org-zdr", "title": "ZDR Meeting", "created_at": "2026-01-01T00:00:00+00:00"}),
    ), patch("backend.worker.update_note_status_async", AsyncMock(return_value=True)), patch(
        "backend.worker._fetch_audio_bytes", AsyncMock(return_value=(b"audio-bytes", "audio/wav"))
    ), patch(
        "backend.worker.get_org_settings_async",
        AsyncMock(return_value={"org_id": "org-zdr", "retention_days": 30, "zero_data_retention": True}),
    ), patch("backend.worker.transcribe_audio", transcribe), patch(
        "backend.worker.get_pending_commitments_async", AsyncMock(return_value=[])
    ), patch("backend.worker.analyze_transcript", return_value=analysis), patch(
        "backend.worker.save_note_async", AsyncMock(return_value=None)
    ), patch("backend.worker.add_note_to_vector_db_async", AsyncMock(return_value=None)), patch(
        "backend.worker.get_commitments_async", AsyncMock(return_value=[])
    ), patch("backend.worker.detect_cross_meeting_intelligence", return_value=[]):
        result = asyncio.run(
            process_meeting_audio(
                {},
                "note-zdr",
                "org-zdr",
                "user-zdr",
                "vocalis/org-zdr/note-zdr",
                "https://res.cloudinary.com/test/audio.wav",
            )
        )

    assert result["status"] == "ready"
    transcribe.assert_called_once()
    assert transcribe.call_args.kwargs.get("mip_opt_out") is True


# 30. cleanup_expired_audio deletes aged audio unless an active share link exists
def test_cleanup_expired_audio_respects_retention_and_active_share():
    from backend.worker import cleanup_expired_audio, WorkerSettings

    old_timestamp = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
    fresh_timestamp = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    notes = [
        {
            "id": "old-note",
            "org_id": "org-1",
            "audio_public_id": "vocalis/org-1/old-note",
            "audio_path": "",
            "created_at": old_timestamp,
        },
        {
            "id": "shared-note",
            "org_id": "org-1",
            "audio_public_id": "vocalis/org-1/shared-note",
            "audio_path": "",
            "created_at": old_timestamp,
        },
        {
            "id": "fresh-note",
            "org_id": "org-1",
            "audio_public_id": "vocalis/org-1/fresh-note",
            "audio_path": "",
            "created_at": fresh_timestamp,
        },
    ]
    delete_audio = MagicMock(return_value=True)
    clear_audio = AsyncMock(return_value=True)

    async def _has_active(note_id, org_id="org_dev_default"):
        return note_id == "shared-note"

    with patch(
        "backend.worker.get_notes_for_audio_cleanup_async", AsyncMock(return_value=notes)
    ), patch(
        "backend.worker.get_org_settings_async",
        AsyncMock(return_value={"org_id": "org-1", "retention_days": 30, "zero_data_retention": True}),
    ), patch(
        "backend.worker.has_active_share_link_async", side_effect=_has_active
    ), patch(
        "backend.worker.delete_audio_object", delete_audio
    ), patch(
        "backend.worker.clear_note_audio_async", clear_audio
    ):
        result = asyncio.run(cleanup_expired_audio({}))

    assert result["scanned"] == 3
    assert result["deleted"] == ["old-note"]
    assert "shared-note" in result["skipped_active_share"]
    assert "fresh-note" in result["skipped_retention"]
    delete_audio.assert_called_once_with("vocalis/org-1/old-note")
    clear_audio.assert_awaited_once_with("old-note", org_id="org-1")
    assert WorkerSettings.cron_jobs


# ---------------------------------------------------------------------------
# Phase 3C: outgoing webhooks + meeting URL ingestion
# ---------------------------------------------------------------------------
class _FakeWebhookResponse:
    def __init__(self, status_code: int = 200):
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeWebhookClient:
    def __init__(self, status_code: int = 200):
        self.status_code = status_code
        self.posts: list[dict] = []
        _FakeWebhookClient.last = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def post(self, url, json=None):
        self.posts.append({"url": url, "json": json})
        return _FakeWebhookResponse(self.status_code)


def _run_worker_with_webhooks(status_code: int = 200):
    """Runs process_meeting_audio with deterministic stubs and webhook capture."""
    from backend.worker import process_meeting_audio

    transcription = {
        "transcript": "Alice will ship the release tomorrow.",
        "deepgram_summary": "Release planning.",
        "utterances": [
            {
                "speaker": "Speaker 1",
                "start": 0.0,
                "end": 2.0,
                "text": "Alice will ship the release tomorrow.",
            }
        ],
    }
    analysis = {
        "summary": "Release planning.",
        "commitments": [
            {
                "owner": "Alice",
                "commitment_text": "Ship the release tomorrow.",
                "verified": True,
            }
        ],
        "fulfilled_commitment_ids": [],
    }
    alerts = [
        {
            "type": "contradiction",
            "message": "Deadline moved from Monday to Tuesday.",
        }
    ]
    fake_client = _FakeWebhookClient(status_code=status_code)

    with patch(
        "backend.worker.get_note_status_async",
        AsyncMock(
            return_value={
                "id": "note-webhook",
                "org_id": "org-webhook",
                "title": "Release Sync",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        ),
    ), patch("backend.worker.update_note_status_async", AsyncMock(return_value=True)), patch(
        "backend.worker._fetch_audio_bytes",
        AsyncMock(return_value=(b"audio-bytes", "audio/wav")),
    ), patch(
        "backend.worker.get_org_settings_async",
        AsyncMock(
            return_value={
                "org_id": "org-webhook",
                "retention_days": 30,
                "zero_data_retention": True,
                "slack_webhook_url": "https://hooks.slack.com/services/test",
                "custom_webhook_url": "https://example.com/hooks/meetings",
            }
        ),
    ), patch(
        "backend.worker.transcribe_audio", MagicMock(return_value=transcription)
    ), patch(
        "backend.worker.get_pending_commitments_async", AsyncMock(return_value=[])
    ), patch(
        "backend.worker.analyze_transcript", return_value=analysis
    ), patch(
        "backend.worker.save_note_async", AsyncMock(return_value=None)
    ), patch(
        "backend.worker.add_note_to_vector_db_async", AsyncMock(return_value=None)
    ), patch(
        "backend.worker.get_commitments_async", AsyncMock(return_value=[])
    ), patch(
        "backend.worker.detect_cross_meeting_intelligence", return_value=alerts
    ), patch(
        "backend.worker.save_intelligence_alerts_async", AsyncMock(return_value=None)
    ), patch(
        "backend.worker.httpx.AsyncClient",
        lambda *args, **kwargs: fake_client,
    ):
        result = asyncio.run(
            process_meeting_audio(
                {},
                "note-webhook",
                "org-webhook",
                "user-webhook",
                "vocalis/org-webhook/note-webhook",
                "https://res.cloudinary.com/test/audio.wav",
            )
        )
    return result, fake_client


# 31. Worker POSTs a formatted summary/commitments/alerts to Slack + custom webhooks
def test_worker_dispatches_slack_and_custom_webhooks_on_ready():
    result, fake_client = _run_worker_with_webhooks(status_code=200)

    assert result["status"] == "ready"
    posted_urls = {post["url"] for post in fake_client.posts}
    assert "https://hooks.slack.com/services/test" in posted_urls
    assert "https://example.com/hooks/meetings" in posted_urls

    payload = fake_client.posts[0]["json"]
    assert payload["event"] == "meeting.ready"
    assert payload["note_id"] == "note-webhook"
    assert payload["org_id"] == "org-webhook"
    assert payload["summary"] == "Release planning."
    assert payload["commitments"][0]["commitment_text"] == "Ship the release tomorrow."
    assert payload["verified_commitments"][0]["owner"] == "Alice"
    assert payload["alerts"][0]["type"] == "contradiction"
    assert "text" in payload


# 32. A webhook returning 500 is logged and never fails the meeting job
def test_worker_webhook_failure_is_graceful():
    result, fake_client = _run_worker_with_webhooks(status_code=500)

    assert result["status"] == "ready"
    # Both configured destinations were attempted despite the failures.
    assert len(fake_client.posts) == 2


# 33. Meeting URL ingestion returns 202, scopes the note to org_id, validates URLs
def test_meeting_url_ingest_returns_202_and_is_org_scoped():
    org_id = f"org_ingest_{uuid4().hex[:8]}"

    async def _tenant():
        return org_id, "user_ingest"

    enqueue = AsyncMock(return_value=True)
    app.dependency_overrides[get_current_tenant] = _tenant
    note_id = None
    try:
        with patch("backend.main.enqueue_meeting_processing", enqueue), patch(
            "backend.main.SYNC_PROCESSING", False
        ):
            response = client.post(
                "/api/meetings/ingest-url",
                json={
                    "meeting_url": "https://meetings.example.com/recordings/abc.wav",
                    "title": "Calendar Sync",
                    "calendar_event_id": "evt_123",
                },
            )

        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "processing"
        assert body["org_id"] == org_id
        assert body["calendar_event_id"] == "evt_123"
        note_id = body["note_id"]
        enqueue.assert_awaited_once()
        args = enqueue.await_args.args
        assert args[0] == note_id
        assert args[1] == org_id
        assert args[4] == "https://meetings.example.com/recordings/abc.wav"

        status_res = client.get(f"/api/notes/{note_id}/status")
        assert status_res.status_code == 200
        assert status_res.json()["status"] == "processing"

        # A different organization cannot read the ingested note.
        other_org = f"org_other_{uuid4().hex[:8]}"

        async def _other_tenant():
            return other_org, "user_other"

        app.dependency_overrides[get_current_tenant] = _other_tenant
        assert client.get(f"/api/notes/{note_id}/status").status_code == 404

        invalid = client.post(
            "/api/meetings/ingest-url", json={"meeting_url": "ftp://nope.example.com/a.wav"}
        )
        assert invalid.status_code == 400
    finally:
        app.dependency_overrides.pop(get_current_tenant, None)
        if note_id:
            _delete_note(note_id)


# 34. Meeting URL ingestion runs inline when the queue is unavailable
def test_meeting_url_ingest_inline_fallback():
    org_id = f"org_ingest_fb_{uuid4().hex[:8]}"

    async def _tenant():
        return org_id, "user_ingest_fb"

    note_id = None
    app.dependency_overrides[get_current_tenant] = _tenant
    try:
        with patch(
            "backend.main.enqueue_meeting_processing",
            AsyncMock(side_effect=RuntimeError("redis down")),
        ), patch(
            "backend.main.process_meeting_audio",
            AsyncMock(return_value={"status": "ready"}),
        ), patch("backend.main.SYNC_PROCESSING", False):
            response = client.post(
                "/api/meetings/ingest-url",
                json={"meeting_url": "https://meetings.example.com/recordings/fb.wav"},
            )

        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "ready"
        assert body["mode"] == "inline_fallback"
        note_id = body["note_id"]
    finally:
        app.dependency_overrides.pop(get_current_tenant, None)
        if note_id:
            _delete_note(note_id)

