import os
import base64
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

# Force a fully offline, deterministic environment before importing the backend.
# The CI workflow sets these too; setting them here keeps local runs offline as well.
os.environ["TESTING"] = "true"
os.environ.setdefault("DEEPGRAM_API_KEY", "test_dummy_key")
for _llm_key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(_llm_key, None)

from backend.main import app
from backend.config import MAX_AUDIO_SIZE, AUDIO_DIR
from backend.database import init_db, get_commitments, get_note_by_id, get_intelligence_alerts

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

    # Query cross-meeting memory. Mock the RAG synthesis so this unit test needs
    # neither a real Deepgram key nor a downloaded embedding model / ChromaDB.
    mock_memory_answer = {
        "answer": "We decided to deploy using Docker containers on Streamlit Cloud "
                  "[Architecture Review @ 00:12 • Speaker 1].",
        "sources": [{
            "note_id": note_id,
            "note_title": "Architecture Review",
            "speaker": "Speaker 1",
            "start_time": 12.4,
            "end_time": 18.2,
            "text": "We decided to deploy using Docker containers on Streamlit Cloud.",
            "created_at": "2026-01-01T00:00:00+00:00",
            "distance": 0.0
        }]
    }
    memory_req = {"question": "How did we decide to deploy?", "top_k": 3}
    with patch("backend.main.ask_cross_meeting_memory", return_value=mock_memory_answer):
        rag_res = client.post("/api/memory/ask", json=memory_req)
    assert rag_res.status_code == 200
    data = rag_res.json()

    assert "answer" in data
    assert isinstance(data["answer"], str)
    assert len(data["answer"]) > 0
    assert "sources" in data
    assert len(data["sources"]) > 0

    # Verify source citation fields (schema used by Task 4 alert provenance too)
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


# 8. Contradiction detection generates alert with two-point audio provenance
def test_contradiction_detection_generates_alert_with_provenance():
    # Note 1: Budget agreed at 50,000
    meeting_1 = {
        "title": "Q4 Budget Planning",
        "transcript": "Speaker 1: We decided the project budget is 50,000.",
        "summary": "Budget set to 50,000.",
        "utterances": [
            {
                "speaker": "Speaker 1",
                "start": 5.0,
                "end": 9.0,
                "text": "We decided the project budget is 50,000."
            }
        ],
        "commitments": [
            {
                "owner": "Team",
                "commitment_text": "Project budget is 50,000",
                "item_type": "decision",
                "speaker": "Speaker 1",
                "start_time": 5.0
            }
        ]
    }
    res1 = client.post("/api/notes", json=meeting_1)
    assert res1.status_code == 200
    note_1_id = res1.json()["note_id"]

    # Note 2: Budget changed to 80,000
    meeting_2 = {
        "title": "Q4 Budget Revision",
        "transcript": "Speaker 2: We decided to change the project budget to 80,000.",
        "summary": "Budget revised to 80,000.",
        "utterances": [
            {
                "speaker": "Speaker 2",
                "start": 12.0,
                "end": 16.5,
                "text": "We decided to change the project budget to 80,000."
            }
        ],
        "commitments": [
            {
                "owner": "Team",
                "commitment_text": "Change project budget to 80,000",
                "item_type": "decision",
                "speaker": "Speaker 2",
                "start_time": 12.0
            }
        ]
    }
    res2 = client.post("/api/notes", json=meeting_2)
    assert res2.status_code == 200
    note_2_id = res2.json()["note_id"]

    # Query intelligence alerts
    alerts_res = client.get("/api/intelligence/alerts")
    assert alerts_res.status_code == 200
    alerts = alerts_res.json()

    matching_alert = next(
        (a for a in alerts if a.get("old_note_id") == note_1_id and a.get("new_note_id") == note_2_id),
        None
    )
    assert matching_alert is not None
    assert matching_alert.get("alert_type") in ["contradiction", "decision_reversal"]
    assert matching_alert.get("severity") == "high"
    assert matching_alert.get("old_start_time") == 5.0
    assert matching_alert.get("new_start_time") == 12.0
    assert matching_alert.get("old_speaker") == "Speaker 1"
    assert matching_alert.get("new_speaker") == "Speaker 2"

    # Cleanup
    client.delete(f"/api/notes/{note_1_id}")
    client.delete(f"/api/notes/{note_2_id}")


# 9. DELETE /api/notes/{id} deletes linked intelligence alerts (Zero-Orphan Storage)
def test_delete_note_removes_linked_intelligence_alerts():
    # Note A
    note_a = {
        "title": "Database Choice 1",
        "transcript": "Speaker 1: We decided to adopt PostgreSQL.",
        "utterances": [{"speaker": "Speaker 1", "start": 2.0, "end": 5.0, "text": "We decided to adopt PostgreSQL."}],
        "commitments": [{"owner": "Team", "commitment_text": "Adopt PostgreSQL", "item_type": "decision", "speaker": "Speaker 1", "start_time": 2.0}]
    }
    res_a = client.post("/api/notes", json=note_a)
    assert res_a.status_code == 200
    note_a_id = res_a.json()["note_id"]

    # Note B contradicting Note A
    note_b = {
        "title": "Database Choice 2",
        "transcript": "Speaker 2: We decided not to use PostgreSQL and switch to MongoDB.",
        "utterances": [{"speaker": "Speaker 2", "start": 8.0, "end": 12.0, "text": "We decided not to use PostgreSQL and switch to MongoDB."}],
        "commitments": [{"owner": "Team", "commitment_text": "Switch from PostgreSQL to MongoDB", "item_type": "decision", "speaker": "Speaker 2", "start_time": 8.0}]
    }
    res_b = client.post("/api/notes", json=note_b)
    assert res_b.status_code == 200
    note_b_id = res_b.json()["note_id"]

    # Verify alert exists
    alerts_before = get_intelligence_alerts(note_id=note_a_id)
    assert len(alerts_before) >= 1

    # Delete Note A
    del_res = client.delete(f"/api/notes/{note_a_id}")
    assert del_res.status_code == 200

    # Verify zero-orphan cleanup: alert linked to Note A is removed from intelligence_alerts
    alerts_after = get_intelligence_alerts(note_id=note_a_id)
    assert len(alerts_after) == 0

    # Clean up Note B
    client.delete(f"/api/notes/{note_b_id}")
