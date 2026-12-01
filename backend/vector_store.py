import hashlib
import math
from typing import Any, Dict, List, Optional

from sqlalchemy import text

try:
    from .config import DEFAULT_ORG_ID, DEFAULT_USER_ID
    from .database import _get_session_factory, _run_sync, _set_rls_org
except (ImportError, ValueError):
    try:
        from backend.config import DEFAULT_ORG_ID, DEFAULT_USER_ID
        from backend.database import _get_session_factory, _run_sync, _set_rls_org
    except (ImportError, ValueError):
        from config import DEFAULT_ORG_ID, DEFAULT_USER_ID
        from database import _get_session_factory, _run_sync, _set_rls_org

# AI embedding model (lazy loaded)
embedding_model = None


def get_embedding_model():
    global embedding_model
    if embedding_model is None:
        try:
            from sentence_transformers import SentenceTransformer
            embedding_model = SentenceTransformer("all-MiniLM-L6-v2", local_files_only=True)
        except Exception:
            try:
                from sentence_transformers import SentenceTransformer
                import urllib.request
                urllib.request.urlopen("https://huggingface.co", timeout=1.5)
                embedding_model = SentenceTransformer("all-MiniLM-L6-v2")
            except Exception:
                embedding_model = False

    return embedding_model if embedding_model is not False else None


def create_embedding(text_input: str) -> List[float]:
    try:
        model = get_embedding_model()
        if model:
            embedding = model.encode(text_input)
            return [float(x) for x in embedding.tolist()]
    except Exception:
        pass

    # Deterministic 384-dimensional fallback embedding if offline or network unavailable
    vec = [0.0] * 384
    for word in text_input.lower().split():
        h = int(hashlib.md5(word.encode()).hexdigest(), 16)
        idx = h % 384
        vec[idx] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def create_embeddings(texts: list) -> List[List[float]]:
    if not texts:
        return []
    try:
        model = get_embedding_model()
        if model:
            embeddings = model.encode(texts)
            return [[float(x) for x in row] for row in embeddings.tolist()]
    except Exception:
        pass
    return [create_embedding(t) for t in texts]


def _format_pgvector(vec: List[float]) -> str:
    return "[" + ",".join(f"{float(v):.8f}" for v in vec) + "]"


async def add_note_to_vector_db_async(
    note_id: str,
    title: str,
    transcript: str,
    created_at: str,
    summary: str = "",
    utterances: Optional[List[Any]] = None,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
) -> None:
    """
    Indexes both:
    1. Full note document (doc_type='note') for meeting-level semantic search.
    2. Timestamped utterance chunks (doc_type='utterance') with speaker and time range
       for granular Conversational Cross-Meeting Memory RAG.
    Stored in Supabase pgvector (note_embeddings) isolated by org_id.
    """
    rows_to_upsert: List[Dict[str, Any]] = []

    note_doc = f"{title}\n{summary}\n{transcript}".strip()
    rows_to_upsert.append({
        "id": str(note_id),
        "org_id": str(org_id),
        "user_id": str(user_id),
        "note_id": str(note_id),
        "doc_type": "note",
        "note_title": str(title),
        "summary": str(summary or ""),
        "speaker": "Speaker 1",
        "start_time": 0.0,
        "end_time": 0.0,
        "content": note_doc,
        "created_at": str(created_at),
    })

    if utterances and isinstance(utterances, list):
        for idx, u in enumerate(utterances):
            if not isinstance(u, dict):
                continue
            u_text = str(u.get("text", "")).strip()
            if not u_text:
                continue
            speaker = str(u.get("speaker") or "Speaker 1")
            start_t = float(u.get("start", 0.0))
            end_t = float(u.get("end", 0.0))

            utt_id = f"utt_{note_id}_{idx}"
            rows_to_upsert.append({
                "id": utt_id,
                "org_id": str(org_id),
                "user_id": str(user_id),
                "note_id": str(note_id),
                "doc_type": "utterance",
                "note_title": str(title),
                "summary": str(summary or ""),
                "speaker": speaker,
                "start_time": start_t,
                "end_time": end_t,
                "content": u_text,
                "created_at": str(created_at),
            })

    texts_to_embed = [
        r["content"]
        if r["doc_type"] == "note"
        else f"[{r['note_title']}] {r['speaker']} ({r['start_time']:.1f}s): {r['content']}"
        for r in rows_to_upsert
    ]
    embeddings = create_embeddings(texts_to_embed)

    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            for row, vec in zip(rows_to_upsert, embeddings):
                row_params = dict(row)
                row_params["embedding"] = _format_pgvector(vec)
                await session.execute(
                    text("""
                        INSERT INTO note_embeddings
                        (id, org_id, user_id, note_id, doc_type, note_title, summary, speaker, start_time, end_time, content, embedding, created_at)
                        VALUES
                        (:id, :org_id, :user_id, :note_id, :doc_type, :note_title, :summary, :speaker, :start_time, :end_time, :content, CAST(:embedding AS vector), :created_at)
                        ON CONFLICT (id) DO UPDATE SET
                            org_id = EXCLUDED.org_id,
                            user_id = EXCLUDED.user_id,
                            note_id = EXCLUDED.note_id,
                            doc_type = EXCLUDED.doc_type,
                            note_title = EXCLUDED.note_title,
                            summary = EXCLUDED.summary,
                            speaker = EXCLUDED.speaker,
                            start_time = EXCLUDED.start_time,
                            end_time = EXCLUDED.end_time,
                            content = EXCLUDED.content,
                            embedding = EXCLUDED.embedding,
                            created_at = EXCLUDED.created_at
                    """),
                    row_params,
                )


def add_note_to_vector_db(
    note_id: str,
    title: str,
    transcript: str,
    created_at: str,
    summary: str = "",
    utterances: Optional[List[Any]] = None,
    org_id: str = DEFAULT_ORG_ID,
    user_id: str = DEFAULT_USER_ID,
) -> None:
    _run_sync(
        add_note_to_vector_db_async(
            note_id=note_id,
            title=title,
            transcript=transcript,
            created_at=created_at,
            summary=summary,
            utterances=utterances,
            org_id=org_id,
            user_id=user_id,
        )
    )


async def semantic_search_async(
    query: str,
    limit: int = 5,
    org_id: str = DEFAULT_ORG_ID,
) -> List[Dict[str, Any]]:
    """Searches full meeting notes in pgvector using cosine distance (<=>) filtered by org_id."""
    q_vec = _format_pgvector(create_embedding(query))
    session_factory = _get_session_factory()

    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(
                text("""
                    SELECT id, note_id, note_title, summary, content, created_at,
                           (embedding <=> CAST(:q_vec AS vector)) AS distance
                    FROM note_embeddings
                    WHERE org_id = :org_id AND doc_type = 'note'
                    ORDER BY embedding <=> CAST(:q_vec AS vector) ASC
                    LIMIT :limit
                """),
                {"q_vec": q_vec, "org_id": str(org_id), "limit": int(limit)},
            )
            rows = res.mappings().all()

            if not rows:
                res = await session.execute(
                    text("""
                        SELECT id, note_id, note_title, summary, content, created_at,
                               (embedding <=> CAST(:q_vec AS vector)) AS distance
                        FROM note_embeddings
                        WHERE org_id = :org_id
                        ORDER BY embedding <=> CAST(:q_vec AS vector) ASC
                        LIMIT :limit
                    """),
                    {"q_vec": q_vec, "org_id": str(org_id), "limit": int(limit)},
                )
                rows = res.mappings().all()

    matches = []
    for r in rows:
        matches.append({
            "id": r.get("note_id") or r.get("id"),
            "transcript": r.get("content") or "",
            "metadata": {
                "title": r.get("note_title") or "Meeting Note",
                "created_at": r.get("created_at") or "",
                "summary": r.get("summary") or "",
            },
            "distance": float(r.get("distance") or 0.0),
        })
    return matches


def semantic_search(
    query: str,
    limit: int = 5,
    org_id: str = DEFAULT_ORG_ID,
) -> List[Dict[str, Any]]:
    return _run_sync(semantic_search_async(query=query, limit=limit, org_id=org_id))


async def search_utterances_async(
    query: str,
    limit: int = 6,
    org_id: str = DEFAULT_ORG_ID,
) -> List[Dict[str, Any]]:
    """
    Searches across timestamped meeting utterances in pgvector using cosine distance (<=>)
    strictly isolated to org_id.
    """
    q_vec = _format_pgvector(create_embedding(query))
    session_factory = _get_session_factory()

    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            res = await session.execute(
                text("""
                    SELECT id, note_id, note_title, speaker, start_time, end_time, content, created_at,
                           (embedding <=> CAST(:q_vec AS vector)) AS distance
                    FROM note_embeddings
                    WHERE org_id = :org_id AND doc_type = 'utterance'
                    ORDER BY embedding <=> CAST(:q_vec AS vector) ASC
                    LIMIT :limit
                """),
                {"q_vec": q_vec, "org_id": str(org_id), "limit": int(limit)},
            )
            rows = res.mappings().all()

            if not rows:
                res = await session.execute(
                    text("""
                        SELECT id, note_id, note_title, speaker, start_time, end_time, content, created_at,
                               (embedding <=> CAST(:q_vec AS vector)) AS distance
                        FROM note_embeddings
                        WHERE org_id = :org_id
                        ORDER BY embedding <=> CAST(:q_vec AS vector) ASC
                        LIMIT :limit
                    """),
                    {"q_vec": q_vec, "org_id": str(org_id), "limit": int(limit)},
                )
                rows = res.mappings().all()

    matched_sources = []
    for r in rows:
        matched_sources.append({
            "note_id": r.get("note_id") or r.get("id"),
            "note_title": r.get("note_title") or "Recorded Meeting",
            "created_at": r.get("created_at") or "",
            "speaker": r.get("speaker") or "Speaker 1",
            "start_time": float(r.get("start_time") or 0.0),
            "end_time": float(r.get("end_time") or 0.0),
            "text": r.get("content") or "",
            "distance": float(r.get("distance") or 0.0),
        })
    return matched_sources


def search_utterances(
    query: str,
    limit: int = 6,
    org_id: str = DEFAULT_ORG_ID,
) -> List[Dict[str, Any]]:
    return _run_sync(search_utterances_async(query=query, limit=limit, org_id=org_id))


async def delete_note_from_vector_db_async(
    note_id: str,
    org_id: str = DEFAULT_ORG_ID,
) -> None:
    """Zero-Orphan Cleanup: deletes all pgvector embeddings for note_id within org_id."""
    session_factory = _get_session_factory()
    async with session_factory() as session:
        async with session.begin():
            await _set_rls_org(session, org_id)
            await session.execute(
                text("""
                    DELETE FROM note_embeddings
                    WHERE org_id = :org_id AND (note_id = :note_id OR id = :note_id)
                """),
                {"org_id": str(org_id), "note_id": str(note_id)},
            )


def delete_note_from_vector_db(
    note_id: str,
    org_id: str = DEFAULT_ORG_ID,
) -> None:
    _run_sync(delete_note_from_vector_db_async(note_id=note_id, org_id=org_id))
