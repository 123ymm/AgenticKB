"""执行仓储：只处理任务状态和检查点；业务授权由工作区服务完成。"""
from psycopg.types.json import Jsonb


class WorkspaceExecutionsSession:
    async def record_preview(self, workspace_id, step, input_id, result=None, error=None, secondary_id=None):
        """试跑记录只保存样本，不移动步骤的正式结果指针，也不影响下游状态。"""
        from uuid import uuid4
        await self._conn.execute(
            """INSERT INTO kb_workspace_step_runs
            (run_id,workspace_id,step_id,config_version,config,input_table_id,status,error)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (str(uuid4()), workspace_id, step['step_id'], step['version'],
             Jsonb({**step['config'], '_is_preview': True, '_preview_result': result, '_resolved_secondary_table_id': secondary_id}),
             input_id, 'failed' if error else 'completed', error),
        )

    async def execution(self, workspace_id, execution_id, *, lock=False):
        return await (await self._conn.execute(
            'SELECT * FROM kb_workspace_executions WHERE workspace_id=%s AND execution_id=%s'
            + (' FOR UPDATE' if lock else ''), (workspace_id, execution_id),
        )).fetchone()

    async def executions(self, workspace_id):
        # 列表不传输冻结配置和正文，避免轮询时重复传输大量资料。
        return await (await self._conn.execute(
            """SELECT execution_id,target_step_id,mode,status,next_step,attempts,error,
            cancel_requested,created_at,updated_at,jsonb_array_length(plan) AS total_steps,
            plan->-1->>'title' AS target_title,
            plan->-1->'latest_outputs' AS outputs,
            (SELECT count(*) FROM kb_workspace_execution_batches b WHERE b.execution_id=e.execution_id) AS completed_batches
            FROM kb_workspace_executions e WHERE workspace_id=%s ORDER BY created_at DESC LIMIT 100""",
            (workspace_id,),
        )).fetchall()

    async def execution_by_key(self, workspace_id, key):
        return await (await self._conn.execute(
            'SELECT * FROM kb_workspace_executions WHERE workspace_id=%s AND idempotency_key=%s',
            (workspace_id, key),
        )).fetchone()

    async def execution_user(self, user_id):
        return await (await self._conn.execute('SELECT * FROM kb_users WHERE id=%s', (user_id,))).fetchone()

    async def execution_references_table(self, workspace_id, table_id):
        return await (await self._conn.execute(
            """SELECT 1 FROM kb_workspace_executions e, jsonb_array_elements(e.plan) s
            WHERE e.workspace_id=%s AND (s->>'input_table_id'=%s OR s->>'latest_table_id'=%s
            OR s->'config'->>'secondary_table_id'=%s
            OR EXISTS (SELECT 1 FROM jsonb_each(COALESCE(NULLIF(s->'latest_outputs','null'::jsonb),'{}'::jsonb)) o
                WHERE o.value->>'table_id'=%s)) LIMIT 1""",
            (workspace_id, table_id, table_id, table_id, table_id),
        )).fetchone()

    async def active_execution(self, workspace_id):
        return await (await self._conn.execute(
            "SELECT 1 FROM kb_workspace_executions WHERE workspace_id=%s AND status IN ('queued','running')",
            (workspace_id,),
        )).fetchone()

    async def create_execution(self, execution_id, workspace_id, step_id, user_id, key, mode, plan):
        return await (await self._conn.execute(
            """INSERT INTO kb_workspace_executions
            (execution_id,workspace_id,target_step_id,created_by,idempotency_key,mode,plan)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (execution_id, workspace_id, step_id, user_id, key, mode, Jsonb(plan)),
        )).fetchone()

    async def set_execution_status(self, execution_id, status, error=None):
        await self._conn.execute(
            "UPDATE kb_workspace_executions SET status=%s,error=%s,updated_at=now() WHERE execution_id=%s",
            (status, error, execution_id),
        )

    async def cancel_execution(self, execution_id):
        await self._conn.execute(
            """UPDATE kb_workspace_executions SET cancel_requested=true,updated_at=now(),
            status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END
            WHERE execution_id=%s AND status IN ('queued','running')""", (execution_id,),
        )

    async def retry_execution(self, execution_id):
        await self._conn.execute(
            """UPDATE kb_workspace_executions SET status='queued',cancel_requested=false,error=NULL,
            attempts=attempts+1,updated_at=now() WHERE execution_id=%s""", (execution_id,),
        )

    async def advance_execution(self, execution_id, plan, next_step):
        # 必须与结果表、步骤历史在同一事务提交，避免重启后重复写入结果。
        await self._conn.execute(
            "UPDATE kb_workspace_executions SET plan=%s,next_step=%s,updated_at=now() WHERE execution_id=%s",
            (Jsonb(plan), next_step, execution_id),
        )

    async def execution_batch(self, execution_id, step_id, index):
        row = await (await self._conn.execute(
            'SELECT result FROM kb_workspace_execution_batches WHERE execution_id=%s AND step_id=%s AND batch_index=%s',
            (execution_id, step_id, index),
        )).fetchone()
        return row['result'] if row else None

    async def save_execution_batch(self, execution_id, step_id, index, result):
        await self._conn.execute(
            """INSERT INTO kb_workspace_execution_batches VALUES (%s,%s,%s,%s)
            ON CONFLICT (execution_id,step_id,batch_index) DO NOTHING""",
            (execution_id, step_id, index, Jsonb(result)),
        )
