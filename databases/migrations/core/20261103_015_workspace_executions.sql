-- W07：一轮执行固定步骤配置，进度与 AI 批次检查点独立持久化。
CREATE TABLE IF NOT EXISTS kb_workspace_executions (
    execution_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES kb_workspaces(workspace_id) ON DELETE CASCADE,
    target_step_id TEXT NOT NULL,
    created_by TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('update','rerun')),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','failed','cancelled')),
    plan JSONB NOT NULL,
    next_step INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 1,
    cancel_requested BOOLEAN NOT NULL DEFAULT FALSE,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, idempotency_key)
);
CREATE UNIQUE INDEX IF NOT EXISTS kb_workspace_one_active_execution
    ON kb_workspace_executions(workspace_id) WHERE status IN ('queued','running');
CREATE TABLE IF NOT EXISTS kb_workspace_execution_batches (
    execution_id TEXT NOT NULL REFERENCES kb_workspace_executions(execution_id) ON DELETE CASCADE,
    step_id TEXT NOT NULL,
    batch_index INTEGER NOT NULL,
    result JSONB NOT NULL,
    PRIMARY KEY (execution_id, step_id, batch_index)
);
COMMENT ON TABLE kb_workspace_executions IS '工作区执行轮次、冻结配置、步骤进度和错误；重试复用本轮，重跑创建新轮';
COMMENT ON TABLE kb_workspace_execution_batches IS 'AI 已完成批次检查点；仅保存校验通过的结果，重试跳过已完成批次';
