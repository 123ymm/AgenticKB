-- 工作区输入表支持 Excel 与知识库目录两类来源；已有 Excel 表保持兼容。
ALTER TABLE kb_workspace_tables
    ALTER COLUMN upload_id DROP NOT NULL;
ALTER TABLE kb_workspace_tables
    ADD COLUMN IF NOT EXISTS source_kind TEXT NOT NULL DEFAULT 'excel'
        CHECK (source_kind IN ('excel','kb'));
ALTER TABLE kb_workspace_tables
    ADD COLUMN IF NOT EXISTS source_ref JSONB NOT NULL DEFAULT '{}'::jsonb;
