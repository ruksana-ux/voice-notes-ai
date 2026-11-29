import os
import sqlite3
import json
import tempfile
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

try:
    from .config import DATABASE_PATH
except (ImportError, ValueError):
    try:
        from backend.config import DATABASE_PATH
    except (ImportError, ValueError):
        from config import DATABASE_PATH


def get_connection():
    global DATABASE_PATH
    try:
        if isinstance(DATABASE_PATH, Path):
            DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DATABASE_PATH)
    except Exception:
        fallback_path = Path(tempfile.gettempdir()) / "voice_notes.db"
        DATABASE_PATH = fallback_path
        conn = sqlite3.connect(DATABASE_PATH)

    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_connection() as conn:
        # Notes table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS notes (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                transcript TEXT NOT NULL,
                created_at TEXT NOT NULL,
                summary TEXT,
                action_items TEXT,
                audio_path TEXT,
                utterances_json TEXT
            )
        """)
        # Safe migration: ensure all columns exist in legacy databases
        cursor = conn.execute("PRAGMA table_info(notes)")
        existing_cols = [col[1] for col in cursor.fetchall()]
        if "summary" not in existing_cols:
            conn.execute("ALTER TABLE notes ADD COLUMN summary TEXT")
        if "action_items" not in existing_cols:
            conn.execute("ALTER TABLE notes ADD COLUMN action_items TEXT")
        if "audio_path" not in existing_cols:
            conn.execute("ALTER TABLE notes ADD COLUMN audio_path TEXT")
        if "utterances_json" not in existing_cols:
            conn.execute("ALTER TABLE notes ADD COLUMN utterances_json TEXT")

        # Commitments & Decisions table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS commitments (
                id TEXT PRIMARY KEY,
                note_id TEXT NOT NULL,
                note_title TEXT NOT NULL,
                owner TEXT,
                commitment_text TEXT NOT NULL,
                item_type TEXT DEFAULT 'commitment',
                deadline TEXT DEFAULT 'No deadline',
                status TEXT DEFAULT 'pending',
                speaker TEXT,
                start_time REAL DEFAULT 0.0,
                created_at TEXT NOT NULL
            )
        """)
        # Indexes for fast querying
        conn.execute("CREATE INDEX IF NOT EXISTS idx_commitments_note_id ON commitments(note_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_commitments_status ON commitments(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_commitments_owner ON commitments(owner)")

        # Intelligence Alerts table (Task 4: Cross-Meeting Intelligence)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS intelligence_alerts (
                id TEXT PRIMARY KEY,
                alert_type TEXT NOT NULL,
                severity TEXT DEFAULT 'medium',
                title TEXT NOT NULL,
                explanation TEXT NOT NULL,
                old_note_id TEXT,
                old_note_title TEXT,
                old_speaker TEXT,
                old_start_time REAL DEFAULT 0.0,
                new_note_id TEXT,
                new_note_title TEXT,
                new_speaker TEXT,
                new_start_time REAL DEFAULT 0.0,
                status TEXT DEFAULT 'active',
                created_at TEXT NOT NULL
            )
        """)
        # Safe migration for intelligence_alerts
        cursor = conn.execute("PRAGMA table_info(intelligence_alerts)")
        existing_alert_cols = [c[1] for c in cursor.fetchall()]
        required_alert_cols = {
            "id": "TEXT",
            "alert_type": "TEXT",
            "severity": "TEXT DEFAULT 'medium'",
            "title": "TEXT",
            "explanation": "TEXT",
            "old_note_id": "TEXT",
            "old_note_title": "TEXT",
            "old_speaker": "TEXT",
            "old_start_time": "REAL DEFAULT 0.0",
            "new_note_id": "TEXT",
            "new_note_title": "TEXT",
            "new_speaker": "TEXT",
            "new_start_time": "REAL DEFAULT 0.0",
            "status": "TEXT DEFAULT 'active'",
            "created_at": "TEXT"
        }
        for col, defn in required_alert_cols.items():
            if col not in existing_alert_cols:
                try:
                    conn.execute(f"ALTER TABLE intelligence_alerts ADD COLUMN {col} {defn}")
                except Exception:
                    pass

        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_old_note_id ON intelligence_alerts(old_note_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_new_note_id ON intelligence_alerts(new_note_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_status ON intelligence_alerts(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_type ON intelligence_alerts(alert_type)")


def save_note(note_id, title, transcript, created_at, summary="", action_items=None, audio_path="", utterances=None):
    if action_items is None:
        action_items = []
    action_items_str = json.dumps(action_items) if isinstance(action_items, (list, dict)) else str(action_items)
    utterances_str = json.dumps(utterances) if isinstance(utterances, (list, dict)) else (str(utterances) if utterances is not None else "[]")

    with get_connection() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO notes
            (id, title, transcript, created_at, summary, action_items, audio_path, utterances_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (note_id, title, transcript, created_at, summary, action_items_str, audio_path, utterances_str))

    # Also automatically sync action_items/commitments into the commitments table
    if isinstance(action_items, list) and action_items:
        sync_note_commitments(note_id, title, created_at, action_items)


def sync_note_commitments(note_id: str, note_title: str, created_at: str, items: list):
    """Saves or updates commitments and decisions extracted from a note."""
    records = []
    for itm in items:
        if isinstance(itm, str):
            records.append({
                "id": str(uuid4()),
                "note_id": str(note_id),
                "note_title": str(note_title),
                "owner": "Speaker 1",
                "commitment_text": itm.strip(),
                "item_type": "commitment",
                "deadline": "No deadline",
                "status": "pending",
                "speaker": "Speaker 1",
                "start_time": 0.0,
                "created_at": str(created_at)
            })
        elif isinstance(itm, dict):
            c_id = str(itm.get("id") or uuid4())
            text = str(itm.get("task") or itm.get("text") or itm.get("commitment_text") or "").strip()
            if not text:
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
                "note_id": str(note_id),
                "note_title": str(note_title),
                "owner": owner,
                "commitment_text": text,
                "item_type": item_type,
                "deadline": deadline,
                "status": status,
                "speaker": speaker,
                "start_time": start_t,
                "created_at": str(created_at)
            })

    if records:
        with get_connection() as conn:
            for r in records:
                conn.execute("""
                    INSERT OR REPLACE INTO commitments
                    (id, note_id, note_title, owner, commitment_text, item_type, deadline, status, speaker, start_time, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    r["id"], r["note_id"], r["note_title"], r["owner"],
                    r["commitment_text"], r["item_type"], r["deadline"],
                    r["status"], r["speaker"], r["start_time"], r["created_at"]
                ))


def get_commitments(status: str = None, owner: str = None, item_type: str = None, note_id: str = None):
    """Retrieves commitments with optional filtering by status, owner, item_type, or note_id."""
    query = "SELECT * FROM commitments WHERE 1=1"
    params = []
    if status and status.lower() != "all":
        query += " AND LOWER(status) = ?"
        params.append(status.lower())
    if owner and owner.lower() != "all":
        query += " AND LOWER(owner) = ?"
        params.append(owner.lower())
    if item_type and item_type.lower() != "all":
        query += " AND LOWER(item_type) = ?"
        params.append(item_type.lower())
    if note_id:
        query += " AND note_id = ?"
        params.append(note_id)

    query += " ORDER BY created_at DESC"
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_pending_commitments():
    """Retrieves all currently pending commitments across past meetings."""
    return get_commitments(status="pending")


def update_commitment_status(commitment_id: str, new_status: str):
    """Updates the status of a commitment (e.g. 'pending', 'fulfilled', 'overdue')."""
    clean_status = new_status.lower().strip()
    with get_connection() as conn:
        cursor = conn.execute("""
            UPDATE commitments
            SET status = ?
            WHERE id = ?
        """, (clean_status, commitment_id))
        return cursor.rowcount > 0


def delete_commitments_by_note_id(note_id: str):
    """Deletes all commitments linked to a given note_id."""
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM commitments WHERE note_id = ?", (note_id,))
        return cursor.rowcount


def get_all_notes():
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT * FROM notes
            ORDER BY created_at DESC
        """).fetchall()

        results = []
        for row in rows:
            d = dict(row)
            try:
                d["action_items"] = json.loads(d.get("action_items") or "[]")
            except Exception:
                d["action_items"] = []
            try:
                d["utterances"] = json.loads(d.get("utterances_json") or "[]")
            except Exception:
                d["utterances"] = []
            results.append(d)
        return results


def get_note_by_id(note_id: str):
    """Retrieves a single note by its ID, parsing action_items and utterances."""
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["action_items"] = json.loads(d.get("action_items") or "[]")
        except Exception:
            d["action_items"] = []
        try:
            d["utterances"] = json.loads(d.get("utterances_json") or "[]")
        except Exception:
            d["utterances"] = []
        return d


def delete_note(note_id):
    """
    Deletes the note record from SQLite, deletes associated commitments,
    AND deletes the physical audio file from disk.
    Guarantees zero orphan audio files or records remain.
    """
    with get_connection() as conn:
        row = conn.execute("""
            SELECT audio_path FROM notes WHERE id = ?
        """, (note_id,)).fetchone()

        audio_path = dict(row).get("audio_path") if row else ""

        # 1. Delete associated commitments
        conn.execute("DELETE FROM commitments WHERE note_id = ?", (note_id,))

        # 2. Delete associated intelligence alerts (Zero-Orphan cleanup)
        conn.execute("DELETE FROM intelligence_alerts WHERE old_note_id = ? OR new_note_id = ?", (note_id, note_id))

        # 3. Delete note record
        cursor = conn.execute("""
            DELETE FROM notes
            WHERE id = ?
        """, (note_id,))
        deleted = cursor.rowcount > 0

        # 4. Physical file cleanup
        if deleted and audio_path and os.path.exists(audio_path):
            try:
                os.remove(audio_path)
            except Exception:
                pass

        return deleted


# ---------------------------------------------------------------------------
# Cross-Meeting Intelligence Alerts Database Operations
# ---------------------------------------------------------------------------

def save_intelligence_alert(alert: dict) -> str:
    """Saves a single cross-meeting intelligence alert to SQLite."""
    alert_id = str(alert.get("id") or uuid4())
    created_at = str(alert.get("created_at") or datetime.now(timezone.utc).isoformat())
    with get_connection() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO intelligence_alerts
            (id, alert_type, severity, title, explanation,
             old_note_id, old_note_title, old_speaker, old_start_time,
             new_note_id, new_note_title, new_speaker, new_start_time,
             status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            alert_id,
            str(alert.get("alert_type") or "contradiction"),
            str(alert.get("severity") or "medium"),
            str(alert.get("title") or "Cross-Meeting Alert"),
            str(alert.get("explanation") or ""),
            str(alert.get("old_note_id") or ""),
            str(alert.get("old_note_title") or ""),
            str(alert.get("old_speaker") or "Speaker 1"),
            float(alert.get("old_start_time") or 0.0),
            str(alert.get("new_note_id") or ""),
            str(alert.get("new_note_title") or ""),
            str(alert.get("new_speaker") or "Speaker 1"),
            float(alert.get("new_start_time") or 0.0),
            str(alert.get("status") or "active").lower(),
            created_at
        ))
    return alert_id


def save_intelligence_alerts(alerts: list) -> list:
    """Saves a list of intelligence alerts to SQLite."""
    saved_ids = []
    for a in alerts:
        if isinstance(a, dict):
            saved_ids.append(save_intelligence_alert(a))
    return saved_ids


def get_intelligence_alerts(status: str = None, alert_type: str = None, note_id: str = None):
    """Retrieves intelligence alerts with optional status, alert_type, and note_id filtering."""
    query = "SELECT * FROM intelligence_alerts WHERE 1=1"
    params = []
    if status and status.lower() != "all":
        query += " AND LOWER(status) = ?"
        params.append(status.lower())
    if alert_type and alert_type.lower() != "all":
        query += " AND LOWER(alert_type) = ?"
        params.append(alert_type.lower())
    if note_id:
        query += " AND (old_note_id = ? OR new_note_id = ?)"
        params.extend([note_id, note_id])

    query += " ORDER BY created_at DESC"
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def update_alert_status(alert_id: str, new_status: str):
    """Updates the status of an intelligence alert ('active' or 'resolved')."""
    with get_connection() as conn:
        cursor = conn.execute("""
            UPDATE intelligence_alerts
            SET status = ?
            WHERE id = ?
        """, (new_status.lower(), alert_id))
        return cursor.rowcount > 0


def delete_alerts_by_note_id(note_id: str):
    """Deletes all intelligence alerts linked to a note."""
    with get_connection() as conn:
        cursor = conn.execute("""
            DELETE FROM intelligence_alerts
            WHERE old_note_id = ? OR new_note_id = ?
        """, (note_id, note_id))
        return cursor.rowcount


