CREATE TABLE IF NOT EXISTS kb_wiki_draft_schemas (
    artifact_id TEXT PRIMARY KEY,
    schema_json JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by  TEXT NOT NULL DEFAULT ''
);

-- Membership is checked against the Wiki schema by the application.
ALTER TABLE kb_wiki_pages DROP CONSTRAINT IF EXISTS ck_wiki_pages_type;
