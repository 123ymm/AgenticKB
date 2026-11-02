-- 工作区 Excel 来源独立存储；原始对象由上传账登记，不能混入知识制品草稿。
CREATE TABLE IF NOT EXISTS kb_workspace_uploads (
    upload_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES kb_workspaces(workspace_id) ON DELETE CASCADE,
    uploaded_by TEXT NOT NULL,
    file_name TEXT NOT NULL,
    bucket TEXT NOT NULL,
    object_key TEXT NOT NULL UNIQUE,
    object_version TEXT,
    sha256 TEXT NOT NULL,
    size_bytes BIGINT NOT NULL,
    sheets_json JSONB NOT NULL,
    state TEXT NOT NULL DEFAULT 'uploading' CHECK (state IN ('uploading','ready','removed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '1 hour'
);
CREATE INDEX IF NOT EXISTS idx_workspace_uploads ON kb_workspace_uploads(workspace_id, expires_at);

CREATE TABLE IF NOT EXISTS kb_workspace_tables (
    table_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES kb_workspaces(workspace_id) ON DELETE CASCADE,
    upload_id TEXT REFERENCES kb_workspace_uploads(upload_id),
    source_kind TEXT NOT NULL DEFAULT 'excel' CHECK (source_kind IN ('excel','kb')),
    source_ref JSONB NOT NULL DEFAULT '{}'::jsonb,
    title TEXT NOT NULL,
    sheet_name TEXT NOT NULL,
    header_row INTEGER NOT NULL CHECK (header_row > 0),
    schema_json JSONB NOT NULL,
    warnings_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    row_count INTEGER NOT NULL CHECK (row_count >= 0),
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at TIMESTAMPTZ,
    UNIQUE(workspace_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_workspace_tables ON kb_workspace_tables(workspace_id, created_at);

CREATE TABLE IF NOT EXISTS kb_workspace_table_rows (
    table_id TEXT NOT NULL REFERENCES kb_workspace_tables(table_id) ON DELETE CASCADE,
    row_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    source_row INTEGER NOT NULL,
    data JSONB NOT NULL,
    PRIMARY KEY(table_id, row_id),
    UNIQUE(table_id, ordinal)
);
