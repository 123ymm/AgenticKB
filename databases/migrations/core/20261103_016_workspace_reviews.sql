-- W08/W10：问题处理与人工改值均保留不可覆盖的审阅记录。
CREATE TABLE IF NOT EXISTS kb_workspace_reviews (
    review_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES kb_workspaces(workspace_id) ON DELETE CASCADE,
    table_id TEXT NOT NULL REFERENCES kb_workspace_tables(table_id),
    kind TEXT NOT NULL CHECK (kind IN ('issue','correction')),
    issue_key TEXT,
    action TEXT NOT NULL CHECK (action IN ('ignored','resolved','reopened','corrected')),
    note TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS kb_workspace_reviews_table ON kb_workspace_reviews(workspace_id,table_id,created_at);
COMMENT ON TABLE kb_workspace_reviews IS '工作区问题处理及人工修改审计，只追加；人工修正记录包含原值、新值、原因和依据';
