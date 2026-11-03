"""W07 执行编排：冻结配置、后台续跑、协作取消和 AI 批次恢复。"""
import asyncio
import logging
from uuid import uuid4

from .workspace_steps import WorkspaceStepsService
from .workspace_service import WorkspaceInputError, WorkspaceNotFound
from .workspace_source_access import assert_step_sources

logger = logging.getLogger(__name__)


class ExecutionCancelled(Exception):
    """用户要求停止；已提交的步骤和批次继续保留。"""


def extraction_batches(rows, field):
    """按稳定输入顺序切批，保证重启及重试使用相同的批次编号。"""
    batch, size = [], 0
    for row in rows:
        length = len(str(row['data'].get(field) or ''))
        if length > 100000:
            raise ValueError('单行正文超过 10 万字符，请先拆分正文')
        if batch and (len(batch) >= 20 or size + length > 100000):
            yield batch
            batch, size = [], 0
        batch.append(row)
        size += length
    if batch:
        yield batch


class WorkspaceExecutionsService(WorkspaceStepsService):
    async def submit(self, user, workspace_id, step_id, key, mode='update'):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id, True)
            existing = await tx.execution_by_key(workspace_id, key)
            if existing:
                if existing['target_step_id'] != step_id or existing['mode'] != mode:
                    raise WorkspaceInputError('同一个提交标识不能用于不同执行请求')
                return {'execution_id': existing['execution_id'], 'status': existing['status']}
            if await tx.active_execution(workspace_id):
                raise WorkspaceInputError('本工作区已有执行任务，请等待完成或取消后再提交')
            steps = self.states(await tx.steps(workspace_id))
            lookup = {s['step_id']: s for s in steps}
            if step_id not in lookup:
                raise WorkspaceNotFound()
            ordered = self.ordered_steps(lookup, step_id)
            await assert_step_sources(tx, user, workspace_id, ordered)
            fields = ('step_id', 'title', 'operator', 'config', 'version', 'parent_step_id',
                      'input_table_id', 'latest_table_id', 'latest_outputs', 'state')
            plan = [{**{key: s.get(key) for key in fields},
                     'reuse': mode == 'update' and s['state'] == 'completed'} for s in ordered]
            row = await tx.create_execution(str(uuid4()), workspace_id, step_id, user['id'], key, mode, plan)
            return {'execution_id': row['execution_id'], 'status': row['status']}

    async def list_executions(self, user, workspace_id):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id)
            return {'items': await tx.executions(workspace_id)}

    async def control(self, user, workspace_id, execution_id, action):
        async with self._db.transaction() as tx:
            # 取消只读工作区权限，不等待执行中的工作区写锁。
            await self.access(tx, user, workspace_id, action == 'retry')
            row = await tx.execution(workspace_id, execution_id, lock=True)
            if not row:
                raise WorkspaceNotFound()
            if action == 'cancel':
                await tx.cancel_execution(execution_id)
            else:
                if row['status'] not in {'failed', 'cancelled'}:
                    raise WorkspaceInputError('只有失败或已取消的执行可以继续')
                if await tx.active_execution(workspace_id):
                    raise WorkspaceInputError('本工作区已有执行任务')
                await tx.retry_execution(execution_id)
            return {'execution_id': execution_id}

    async def extract_batches(self, execution, step, columns, rows, domain):
        from .workspace_ai import extract
        result_rows, result_columns = [], columns
        for index, batch in enumerate(extraction_batches(rows, step['config'].get('field'))):
            async with self._db.transaction() as tx:
                current = await tx.execution(execution['workspace_id'], execution['execution_id'])
                if current['cancel_requested']:
                    raise ExecutionCancelled()
                saved = await tx.execution_batch(execution['execution_id'], step['step_id'], index)
            if saved is None:
                out_columns, out_rows = await extract(columns, batch, step['config'], domain)
                saved = {'columns': out_columns, 'rows': out_rows}
                async with self._db.transaction() as tx:
                    await tx.save_execution_batch(execution['execution_id'], step['step_id'], index, saved)
            result_columns = saved['columns']
            result_rows.extend(saved['rows'])
        return result_columns, result_rows

    async def run(self, workspace_id, execution_id):
        """每一步独立提交；异常回滚当前步骤，保留此前步骤和已完成 AI 批次。"""
        try:
            while True:
                async with self._db.transaction() as tx:
                    job = await tx.execution(workspace_id, execution_id, lock=True)
                    if job['status'] not in {'queued', 'running'}:
                        return
                    if job['cancel_requested']:
                        await tx.set_execution_status(execution_id, 'cancelled')
                        return
                    if job['next_step'] >= len(job['plan']):
                        await tx.set_execution_status(execution_id, 'completed')
                        return
                    await tx.set_execution_status(execution_id, 'running')
                    # 每一步重新读取用户角色，撤权后不能凭提交时的管理员身份继续执行。
                    user = await tx.execution_user(job['created_by'])
                    if not user or user.get('status') == 'disabled':
                        raise WorkspaceNotFound()
                    step = job['plan'][job['next_step']]
                    if step['reuse']:
                        await self.access(tx, user, workspace_id)
                        await assert_step_sources(tx, user, workspace_id, [step])
                        await tx.advance_execution(execution_id, job['plan'], job['next_step'] + 1)
                        continue
                async def extract_batch(s, c, r, d):
                    return await self.extract_batches(job, s, c, r, d)
                result = await self.execute(user, workspace_id, step['step_id'], execution=job, batch_extract=extract_batch)
                if result.get('failed') or result.get('cancelled'):
                    return
        except ExecutionCancelled:
            async with self._db.transaction() as tx:
                await tx.set_execution_status(execution_id, 'cancelled')
        except Exception as exc:
            logger.exception('Workspace execution %s failed', execution_id)
            async with self._db.transaction() as tx:
                await tx.set_execution_status(execution_id, 'failed',
                    str(exc) if isinstance(exc, WorkspaceInputError) else '执行中断，请检查服务后重试；已完成进度已保留')


async def execution_worker(pool):
    """数据库为任务源；会话锁防止多进程重复执行，进程退出自动释放并由下一轮恢复。"""
    from ..db_workspace_sources import WorkspaceSourcesDB
    service = WorkspaceExecutionsService(WorkspaceSourcesDB(pool))
    while True:
        try:
            async with pool.connection() as conn:
                jobs = await (await conn.execute(
                    "SELECT execution_id,workspace_id FROM kb_workspace_executions WHERE status IN ('queued','running') ORDER BY created_at LIMIT 100"
                )).fetchall()
                await conn.commit()
                for job in jobs:
                    key = 'workspace-execution:' + job['execution_id']
                    locked = await (await conn.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS acquired', (key,))).fetchone()
                    await conn.commit()
                    if not locked['acquired']:
                        continue
                    try:
                        await service.run(job['workspace_id'], job['execution_id'])
                    finally:
                        await conn.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))', (key,))
                        await conn.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception('Workspace execution worker poll failed')
        await asyncio.sleep(2)
