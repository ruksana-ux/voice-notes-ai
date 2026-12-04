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

-- ===========================================================================
-- Phase 3A: B2B/B2B2C Safeguards (speaker resolution, verification, sharing,
-- organization privacy settings & retention)
-- ===========================================================================

-- 6. Notes: resolved speaker names (e.g. {"Speaker 1": "Alice"})
ALTER TABLE notes ADD COLUMN IF NOT EXISTS speaker_map JSONB DEFAULT '{}'::jsonb;
UPDATE notes SET speaker_map = '{}'::jsonb WHERE speaker_map IS NULL;

-- 7. Commitments: raw diarization speaker id + human verification stamp
ALTER TABLE commitments ADD COLUMN IF NOT EXISTS speaker_id TEXT;
ALTER TABLE commitments ADD COLUMN IF NOT EXISTS verified BOOLEAN DEFAULT FALSE;
ALTER TABLE commitments ADD COLUMN IF NOT EXISTS verified_by TEXT;
UPDATE commitments SET verified = FALSE WHERE verified IS NULL;
CREATE INDEX IF NOT EXISTS idx_commitments_org_verified
    ON commitments (org_id, verified);

-- 8. B2B2C client share links (tokenized, read-only public access)
CREATE TABLE IF NOT EXISTS share_links (
    id TEXT PRIMARY KEY,
    note_id TEXT NOT NULL,
    org_id TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    hide_transcript BOOLEAN DEFAULT FALSE,
    expires_at TIMESTAMPTZ,
    revoked BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE share_links ADD COLUMN IF NOT EXISTS hide_transcript BOOLEAN DEFAULT FALSE;
ALTER TABLE share_links ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;
ALTER TABLE share_links ADD COLUMN IF NOT EXISTS revoked BOOLEAN DEFAULT FALSE;
ALTER TABLE share_links ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW();
UPDATE share_links SET revoked = FALSE WHERE revoked IS NULL;
UPDATE share_links SET hide_transcript = FALSE WHERE hide_transcript IS NULL;

CREATE INDEX IF NOT EXISTS idx_share_links_org_note
    ON share_links (org_id, note_id);
CREATE INDEX IF NOT EXISTS idx_share_links_token
    ON share_links (token);

-- 9. Organization privacy & retention settings
CREATE TABLE IF NOT EXISTS org_settings (
    org_id TEXT PRIMARY KEY,
    retention_days INTEGER DEFAULT 30,
    zero_data_retention BOOLEAN DEFAULT TRUE,
    slack_webhook_url TEXT,
    custom_webhook_url TEXT,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE org_settings ADD COLUMN IF NOT EXISTS retention_days INTEGER DEFAULT 30;
ALTER TABLE org_settings ADD COLUMN IF NOT EXISTS zero_data_retention BOOLEAN DEFAULT TRUE;
-- Phase 3C: outgoing Slack/custom webhook destinations for meeting summaries.
ALTER TABLE org_settings ADD COLUMN IF NOT EXISTS slack_webhook_url TEXT;
ALTER TABLE org_settings ADD COLUMN IF NOT EXISTS custom_webhook_url TEXT;
ALTER TABLE org_settings ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW();
UPDATE org_settings SET retention_days = 30 WHERE retention_days IS NULL;
UPDATE org_settings SET zero_data_retention = TRUE WHERE zero_data_retention IS NULL;

-- 10. Row-Level Security for the Phase 3A tables
ALTER TABLE share_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE org_settings ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS share_links_org_isolation ON share_links;
CREATE POLICY share_links_org_isolation ON share_links
    USING (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id))
    WITH CHECK (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id));

DROP POLICY IF EXISTS org_settings_org_isolation ON org_settings;
CREATE POLICY org_settings_org_isolation ON org_settings
    USING (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id))
    WITH CHECK (org_id = COALESCE(NULLIF(current_setting('app.current_org_id', true), ''), org_id));
