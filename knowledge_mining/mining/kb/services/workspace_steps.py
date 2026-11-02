"""可编辑步骤服务：授权后保存配置，按依赖执行，旧快照始终保留。"""
from uuid import uuid4
from .workspace_service import WorkspaceService, WorkspaceNotFound, WorkspaceArchived, WorkspaceVersionConflict
from .workspace_service import WorkspaceInputError
from .workspace_transform import transform


class WorkspaceStepsService(WorkspaceService):
    async def access(self, tx, user, workspace_id, write=False):
        workspace = await self._workspace(tx, user, workspace_id, for_update=write)
        if write and workspace['status'] != 'active':
            raise WorkspaceArchived()

    @staticmethod
    def states(steps):
        """递归比较配置版本及实际输入快照；上游过期时所有后续步骤均待更新。"""
        lookup = {s['step_id']: s for s in steps}
        visiting = set()
        def visit(step):
            if 'state' in step: return step['state']
            if step['step_id'] in visiting: raise WorkspaceInputError('加工链存在循环')
            visiting.add(step['step_id'])
            parent = lookup.get(step['parent_step_id'])
            upstream_stale = parent is not None and visit(parent) != 'completed'
            input_id = parent['latest_table_id'] if parent else step['input_table_id']
            step['state'] = ('failed' if step.get('last_status') == 'failed' and step.get('last_version') == step['version'] else
                             'unexecuted' if not step['latest_table_id'] else
                             'pending' if step['version'] != step['executed_version'] else
                             'stale' if upstream_stale or input_id != step['executed_input_id'] else 'completed')
            visiting.remove(step['step_id'])
            return step['state']
        for step in steps: visit(step)
        return steps

    async def list(self, user, workspace_id):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id)
            return {'items': self.states(await tx.steps(workspace_id))}

    async def save(self, user, workspace_id, body, step_id=None):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id, True)
            steps = await tx.steps(workspace_id)
            lookup = {s['step_id']: s for s in steps}
            old = lookup.get(step_id)
            if step_id and not old: raise WorkspaceNotFound()
            if old and old['version'] != body['version']: raise WorkspaceVersionConflict()
            parent_id = old['parent_step_id'] if old else body.get('parent_step_id')
            table_id = old['input_table_id'] if old else body.get('input_table_id')
            if bool(parent_id) == bool(table_id): raise WorkspaceInputError('请选择一个输入来源')
            if parent_id and parent_id not in lookup: raise WorkspaceNotFound()
            if table_id and not await tx.get_table(workspace_id, table_id): raise WorkspaceNotFound()
            if not body['title'].strip(): raise WorkspaceInputError('步骤名称不能为空')
            return await tx.save_step(workspace_id, step_id or str(uuid4()), body, table_id, parent_id, bool(old))

    async def history(self, user, workspace_id, step_id):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id)
            if not any(s['step_id'] == step_id for s in await tx.steps(workspace_id)): raise WorkspaceNotFound()
            return {'items': await tx.step_runs(workspace_id, step_id)}

    async def execute(self, user, workspace_id, step_id, preview=False):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id, True)
            steps = self.states(await tx.steps(workspace_id))
            lookup = {s['step_id']: s for s in steps}
            if step_id not in lookup: raise WorkspaceNotFound()
            chain, current = [], lookup[step_id]
            while current:
                chain.insert(0, current)
                current = lookup.get(current['parent_step_id'])
                if len(chain) > 100: raise WorkspaceInputError('加工链超过 100 步')
            if preview and any(s['state'] != 'completed' for s in chain[:-1]):
                raise WorkspaceInputError('请先更新上游步骤后再试跑')
            for step in chain:
                if preview and step['step_id'] != step_id: continue
                if not preview and step['state'] == 'completed': continue
                parent = lookup.get(step['parent_step_id'])
                input_id = parent['latest_table_id'] if parent else step['input_table_id']
                source = await tx.get_table(workspace_id, input_id)
                if not source: raise WorkspaceInputError('输入快照已移除')
                rows = await tx.rows(input_id, 0, source['row_count'])
                try:
                    columns, rows = transform(source['schema_json'], rows, step['operator'], step['config'])
                except (ValueError, TypeError, KeyError) as exc:
                    if preview: raise WorkspaceInputError(str(exc)) from None
                    await tx.record_step_run(workspace_id, step, input_id, None, str(exc))
                    return {'failed': True, 'error': str(exc), 'step_id': step['step_id']}
                if preview: return dict(columns=columns, rows=rows[:50], row_count=len(rows), warnings=[])
                output_id = str(uuid4())
                await tx.create_table(dict(table_id=output_id, workspace_id=workspace_id,
                    upload_id=source['upload_id'], source_kind=source['source_kind'],
                    source_ref={**source['source_ref'], 'processing': {
                        'parent_table_id': input_id, 'step_id': step['step_id'],
                        'operator': step['operator'], 'config': step['config']}},
                    title=step['title'], sheet_name='加工结果', header_row=1, columns=columns, warnings=[],
                    idempotency_key=str(uuid4()), request_hash=str(uuid4()), created_by=user['id']), rows)
                await tx.record_step_run(workspace_id, step, input_id, output_id)
                step['latest_table_id'] = output_id
            return {'table_id': lookup[step_id]['latest_table_id']}
