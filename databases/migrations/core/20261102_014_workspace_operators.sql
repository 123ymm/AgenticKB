-- 扩展 W04 算子白名单，保留既有步骤配置与结果。
ALTER TABLE kb_workspace_steps DROP CONSTRAINT IF EXISTS kb_workspace_steps_operator_check;
ALTER TABLE kb_workspace_steps ADD CONSTRAINT kb_workspace_steps_operator_check
CHECK (operator IN ('filter','select','rename','deduplicate','normalize','merge','join','sections','expand','extract','manual'));
