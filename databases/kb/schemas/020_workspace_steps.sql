-- 可编辑加工步骤与不可变执行记录；结果数据继续使用工作区表快照。
CREATE TABLE IF NOT EXISTS kb_workspace_steps (
 step_id TEXT PRIMARY KEY,
 workspace_id TEXT NOT NULL REFERENCES kb_workspaces(workspace_id),
 title TEXT NOT NULL,
 operator TEXT NOT NULL CHECK (operator IN ('filter','select','rename','deduplicate','normalize','merge','join','sections','expand','extract','manual')),
 config JSONB NOT NULL,
 input_table_id TEXT REFERENCES kb_workspace_tables(table_id),
 parent_step_id TEXT REFERENCES kb_workspace_steps(step_id),
 version INTEGER NOT NULL DEFAULT 1,
 latest_table_id TEXT REFERENCES kb_workspace_tables(table_id),
 executed_version INTEGER,
 executed_input_id TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK ((input_table_id IS NULL) <> (parent_step_id IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_workspace_steps_workspace ON kb_workspace_steps(workspace_id);
CREATE TABLE IF NOT EXISTS kb_workspace_step_runs (
 run_id TEXT PRIMARY KEY,
 workspace_id TEXT NOT NULL REFERENCES kb_workspaces(workspace_id),
 step_id TEXT NOT NULL REFERENCES kb_workspace_steps(step_id),
 config_version INTEGER NOT NULL,
 config JSONB NOT NULL,
 input_table_id TEXT NOT NULL REFERENCES kb_workspace_tables(table_id),
 output_table_id TEXT REFERENCES kb_workspace_tables(table_id),
 status TEXT NOT NULL CHECK (status IN ('completed','failed')),
 error TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_workspace_step_runs_step ON kb_workspace_step_runs(step_id,created_at);
