-- Supabase PostgreSQL + pgvector Multi-Tenant Schema
-- Phase 1 B2B SaaS Migration: Notes, Commitments, Intelligence Alerts & Note Embeddings

CREATE EXTENSION IF NOT EXISTS vector;

-- 1. Notes Table
CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    transcript TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    summary TEXT DEFAULT '',
    action_items TEXT DEFAULT '[]',
    audio_path TEXT DEFAULT '',
    audio_public_id TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ready',
    error_message TEXT DEFAULT '',
    utterances_json TEXT DEFAULT '[]'
);

ALTER TABLE notes ADD COLUMN IF NOT EXISTS audio_public_id TEXT DEFAULT '';
ALTER TABLE notes ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'ready';
ALTER TABLE notes ADD COLUMN IF NOT EXISTS error_message TEXT DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_notes_org_created
    ON notes (org_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notes_org_status
    ON notes (org_id, status);

-- 2. Commitments & Decisions Table
CREATE TABLE IF NOT EXISTS commitments (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    note_id TEXT NOT NULL,
    note_title TEXT NOT NULL,
    owner TEXT,
    commitment_text TEXT NOT NULL,
    item_type TEXT DEFAULT 'commitment',
    deadline TEXT DEFAULT 'No deadline',
    status TEXT DEFAULT 'pending',
    speaker TEXT,
    start_time DOUBLE PRECISION DEFAULT 0.0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_commitments_org_created
    ON commitments (org_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_commitments_org_note
    ON commitments (org_id, note_id);
CREATE INDEX IF NOT EXISTS idx_commitments_org_status
    ON commitments (org_id, status);

-- 3. Cross-Meeting Intelligence Alerts Table
CREATE TABLE IF NOT EXISTS intelligence_alerts (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    alert_type TEXT NOT NULL,
    severity TEXT DEFAULT 'medium',
    title TEXT NOT NULL,
    explanation TEXT NOT NULL,
    old_note_id TEXT,
    old_note_title TEXT,
    old_speaker TEXT,
    old_start_time DOUBLE PRECISION DEFAULT 0.0,
    new_note_id TEXT,
    new_note_title TEXT,
    new_speaker TEXT,
    new_start_time DOUBLE PRECISION DEFAULT 0.0,
    status TEXT DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_alerts_org_created
    ON intelligence_alerts (org_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_org_notes
    ON intelligence_alerts (org_id, old_note_id, new_note_id);
CREATE INDEX IF NOT EXISTS idx_alerts_org_status
    ON intelligence_alerts (org_id, status);

-- 4. Note & Utterance Vector Embeddings Table (pgvector 384-dim for all-MiniLM-L6-v2)
CREATE TABLE IF NOT EXISTS note_embeddings (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    note_id TEXT NOT NULL,
    doc_type TEXT NOT NULL DEFAULT 'note',
    note_title TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    speaker TEXT DEFAULT 'Speaker 1',
    start_time DOUBLE PRECISION DEFAULT 0.0,
    end_time DOUBLE PRECISION DEFAULT 0.0,
    content TEXT NOT NULL,
    embedding vector(384) NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_note_embeddings_org_created
    ON note_embeddings (org_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_note_embeddings_org_note
    ON note_embeddings (org_id, note_id);
CREATE INDEX IF NOT EXISTS idx_note_embeddings_hnsw
    ON note_embeddings USING hnsw (embedding vector_cosine_ops);

-- 5. Row-Level Security (RLS) Multi-Tenant Org Isolation Policies
ALTER TABLE notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE commitments ENABLE ROW LEVEL SECURITY;
ALTER TABLE intelligence_alerts ENABLE ROW LEVEL SECURITY;
ALTER TABLE note_embeddings ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS notes_org_isolation ON notes;
CREATE POLICY notes_org_isolation ON notes
    USING (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id))
    WITH CHECK (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id));

DROP POLICY IF EXISTS commitments_org_isolation ON commitments;
CREATE POLICY commitments_org_isolation ON commitments
    USING (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id))
    WITH CHECK (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id));

DROP POLICY IF EXISTS intelligence_alerts_org_isolation ON intelligence_alerts;
CREATE POLICY intelligence_alerts_org_isolation ON intelligence_alerts
    USING (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id))
    WITH CHECK (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id));

DROP POLICY IF EXISTS note_embeddings_org_isolation ON note_embeddings;
CREATE POLICY note_embeddings_org_isolation ON note_embeddings
    USING (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id))
    WITH CHECK (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id));
