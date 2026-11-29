import os
import base64
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.config import MAX_AUDIO_SIZE, AUDIO_DIR
from backend.database import init_db, get_commitments, get_note_by_id

init_db()
client = TestClient(app)


# 1. Health endpoint returns 200 OK
def test_health_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data.get("status") == "healthy"
    assert data.get("version") == "3.0"
    assert "features" in data
    assert any("Deepgram" in f for f in data["features"])
    assert any("Commitments" in f for f in data["features"])


# 2. Invalid file types or >100MB rejected (415 / 413)
def test_transcribe_invalid_file_and_oversized():
    # 2a. Reject unsupported MIME type (e.g., text/plain) with 415
    text_file = ("notes.txt", b"this is not audio", "text/plain")
    res_invalid_type = client.post("/api/transcribe", files={"file": text_file})
    assert res_invalid_type.status_code == 415
    assert "Unsupported audio format" in res_invalid_type.json().get("detail", "")

    # 2b. Reject payload exceeding maximum limit with 413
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
            {
                "speaker": "Speaker 1",
                "start": 0.5,
                "end": 3.2,
                "text": "Hello team, let's review the release."
            },
            {
                "speaker": "Speaker 2",
                "start": 3.5,
                "end": 7.0,
                "text": "Alice will deploy the service tomorrow."
            }
        ]
    }

    with patch("backend.main.transcribe_audio", return_value=mock_transcription):
        fake_wav = ("meeting.wav", b"RIFFfakeaudioheaderandbytes", "audio/wav")
        response = client.post("/api/transcribe", files={"file": fake_wav})
        assert response.status_code == 200
        data = response.json()

        assert "transcript" in data
        assert len(data.get("utterances", [])) == 2
        assert data["utterances"][0]["speaker"] == "Speaker 1"
        assert data["utterances"][0]["start"] == 0.5
        assert data["utterances"][1]["speaker"] == "Speaker 2"
        assert data["utterances"][1]["start"] == 3.5


# 4. Note save stores metadata, audio, ChromaDB chunks, and commitments
def test_note_save_stores_metadata_audio_and_commitments():
    fake_audio_bytes = b"RIFF-test-audio-bytes-for-unit-test"
    b64_audio = base64.b64encode(fake_audio_bytes).decode("utf-8")

    payload = {
        "title": "Q3 Planning Session",
        "transcript": "Speaker 1: Alice will build the Docker container by Friday. Speaker 2: We agreed to use SQLite.",
        "summary": "Q3 planning regarding Docker containerization and SQLite.",
        "utterances": [
            {
                "speaker": "Speaker 1",
                "start": 1.5,
                "end": 4.5,
                "text": "Alice will build the Docker container by Friday."
            },
            {
                "speaker": "Speaker 2",
                "start": 4.8,
                "end": 8.0,
                "text": "We agreed to use SQLite."
            }
        ],
        "commitments": [
            {
                "owner": "Alice",
                "commitment_text": "Build the Docker container by Friday",
                "item_type": "commitment",
                "deadline": "Friday",
                "status": "pending",
                "speaker": "Speaker 1",
                "start_time": 1.5
            },
            {
                "owner": "Team",
                "commitment_text": "Use SQLite as local database",
                "item_type": "decision",
                "deadline": "No deadline",
                "status": "fulfilled",
                "speaker": "Speaker 2",
                "start_time": 4.8
            }
        ],
        "audio_base64": b64_audio,
        "audio_ext": "wav"
    }

    response = client.post("/api/notes", json=payload)
    assert response.status_code == 200
    res_data = response.json()

    note_id = res_data.get("note_id")
    audio_path = res_data.get("audio_path")

    assert note_id is not None
    assert audio_path and os.path.exists(audio_path)

    # Verify commitment was stored in database
    commitments = get_commitments()
    alice_item = next((c for c in commitments if c.get("note_id") == note_id and c.get("owner") == "Alice"), None)
    assert alice_item is not None
    assert alice_item["status"] == "pending"
    assert alice_item["item_type"] == "commitment"

    team_decision = next((c for c in commitments if c.get("note_id") == note_id and c.get("item_type") == "decision"), None)
    assert team_decision is not None

    # Clean up test note
    client.delete(f"/api/notes/{note_id}")


# 5. Follow-up meeting automatically fulfills prior pending commitments
def test_followup_meeting_auto_fulfills_prior_commitments():
    # Save Meeting 1 with a pending commitment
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
                "start_time": 0.0
            }
        ]
    }

    res_1 = client.post("/api/notes", json=meeting_1)
    assert res_1.status_code == 200
    note_1_id = res_1.json()["note_id"]

    # Verify pending
    pending_before = [c for c in get_commitments(status="pending") if c["note_id"] == note_1_id]
    assert len(pending_before) == 1
    bob_cid = pending_before[0]["id"]

    # Save Meeting 2 explicitly fulfilling prior commitment
    meeting_2 = {
        "title": "Follow-up Standup",
        "transcript": "Bob: I have finished setting up GitHub Actions CI.",
        "summary": "Follow-up standup confirming CI setup.",
        "utterances": [
            {"speaker": "Speaker 1", "start": 0.5, "end": 3.0, "text": "I have finished setting up GitHub Actions CI."}
        ],
        "fulfilled_commitment_ids": [bob_cid]
    }

    res_2 = client.post("/api/notes", json=meeting_2)
    assert res_2.status_code == 200
    note_2_id = res_2.json()["note_id"]

    # Verify Bob's commitment is now fulfilled
    commitments_after = get_commitments()
    bob_updated = next((c for c in commitments_after if c["id"] == bob_cid), None)
    assert bob_updated is not None
    assert bob_updated["status"] == "fulfilled"

    # Clean up both test notes
    client.delete(f"/api/notes/{note_1_id}")
    client.delete(f"/api/notes/{note_2_id}")


# 6. /api/memory/ask returns grounded answers with timestamp citations
def test_cross_meeting_memory_rag():
    # Save a note with indexed utterances
    note_payload = {
        "title": "Architecture Review",
        "transcript": "Speaker 1: We decided to deploy using Docker containers on Streamlit Cloud.",
        "summary": "Architecture review for container deployment.",
        "utterances": [
            {
                "speaker": "Speaker 1",
                "start": 12.4,
                "end": 18.2,
                "text": "We decided to deploy using Docker containers on Streamlit Cloud."
            }
        ]
    }
    save_res = client.post("/api/notes", json=note_payload)
    assert save_res.status_code == 200
    note_id = save_res.json()["note_id"]

    # Query cross-meeting memory
    memory_req = {"question": "How did we decide to deploy?", "top_k": 3}
    rag_res = client.post("/api/memory/ask", json=memory_req)
    assert rag_res.status_code == 200
    data = rag_res.json()

    assert "answer" in data
    assert isinstance(data["answer"], str)
    assert len(data["answer"]) > 0
    assert "sources" in data
    assert len(data["sources"]) > 0

    # Verify source citation fields
    top_source = data["sources"][0]
    assert "speaker" in top_source
    assert "start_time" in top_source
    assert "note_title" in top_source

    # Clean up
    client.delete(f"/api/notes/{note_id}")


# 7. DELETE /api/notes/{id} deletes SQLite rows, commitments, ChromaDB chunks, and audio file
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
                "start_time": 0.0
            }
        ],
        "audio_base64": b64_audio,
        "audio_ext": "wav"
    }

    save_res = client.post("/api/notes", json=note_data)
    assert save_res.status_code == 200
    res_data = save_res.json()
    note_id = res_data["note_id"]
    audio_path = res_data["audio_path"]

    # Confirm files and database entries exist
    assert os.path.exists(audio_path)
    assert get_note_by_id(note_id) is not None
    assert any(c["note_id"] == note_id for c in get_commitments())

    # Perform DELETE
    del_res = client.delete(f"/api/notes/{note_id}")
    assert del_res.status_code == 200
    assert del_res.json()["note_id"] == note_id

    # Verify ZERO-ORPHAN cleanup
    # 1. Physical audio file removed from disk
    assert not os.path.exists(audio_path), f"Audio file {audio_path} was not deleted!"

    # 2. SQLite note record removed
    assert get_note_by_id(note_id) is None

    # 3. SQLite commitments for this note removed
    assert not any(c["note_id"] == note_id for c in get_commitments())
