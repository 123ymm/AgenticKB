-- W01 工作区登记：独立于知识制品，所有写操作使用 version 乐观锁。
CREATE TABLE IF NOT EXISTS kb_workspaces (
    workspace_id TEXT PRIMARY KEY,
    domain_id TEXT NOT NULL,
    title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 100),
    description TEXT NOT NULL DEFAULT '',
    owner_user_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    archived_at TIMESTAMPTZ,
    archived_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_workspaces_domain ON kb_workspaces(domain_id,status,updated_at DESC);
