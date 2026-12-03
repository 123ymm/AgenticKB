CREATE TABLE IF NOT EXISTS kb_wiki_compile_pages (
    batch_id TEXT NOT NULL REFERENCES kb_artifact_batches(batch_id) ON DELETE CASCADE,
    page_key TEXT NOT NULL,
    page_json JSONB NOT NULL,
    PRIMARY KEY (batch_id, page_key)
);
