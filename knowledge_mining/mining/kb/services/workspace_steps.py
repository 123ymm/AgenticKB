"""可编辑步骤服务：授权后保存配置，按依赖执行，旧快照始终保留。"""
from uuid import uuid4
from .workspace_service import WorkspaceService, WorkspaceNotFound, WorkspaceArchived, WorkspaceVersionConflict
from .workspace_service import WorkspaceInputError
from .workspace_transform import transform
from .workspace_outputs import output_specs, build_outputs, output_table
from .workspace_source_access import assert_source_access, assert_step_sources, SourceUnavailable


class WorkspaceStepsService(WorkspaceService):
    @staticmethod
    def dependencies(step):
        refs = [step.get('parent_step_id')]
        if step.get('operator') in {'merge', 'join'}:
            refs.append(step.get('config', {}).get('secondary_step_id'))
        return list(dict.fromkeys(ref for ref in refs if ref))

    @classmethod
    def ordered_steps(cls, lookup, target):
        """按两侧依赖拓扑排序，共享祖先只执行一次，并拒绝缺失依赖和循环。"""
        result, active, done = [], set(), set()
        def visit(step_id):
            if step_id in active: raise WorkspaceInputError('加工链存在循环')
            if step_id in done: return
            if step_id not in lookup: raise WorkspaceInputError('依赖步骤不存在或不属于本工作区')
            if len(active) >= 100: raise WorkspaceInputError('加工链超过 100 步')
            active.add(step_id)
            for parent in cls.dependencies(lookup[step_id]): visit(parent)
            active.remove(step_id); done.add(step_id); result.append(lookup[step_id])
        visit(target)
        return result

    async def access(self, tx, user, workspace_id, write=False):
        workspace = await self._workspace(tx, user, workspace_id, for_update=write)
        if write and workspace['status'] != 'active':
            raise WorkspaceArchived()

    @staticmethod
    def states(steps):
        """递归比较配置版本及实际输入快照；上游过期时所有后续步骤均待更新。"""
        lookup = {s['step_id']: s for s in steps}
        for step in steps: step.pop('state', None)
        visiting = set()
        def visit(step):
            if 'state' in step: return step['state']
            if step['step_id'] in visiting: raise WorkspaceInputError('加工链存在循环')
            visiting.add(step['step_id'])
            parent = lookup.get(step['parent_step_id'])
            dependencies = WorkspaceStepsService.dependencies(step)
            if any(ref not in lookup for ref in dependencies):
                raise WorkspaceInputError('依赖步骤不存在或不属于本工作区')
            dependency_states = [visit(lookup[ref]) for ref in dependencies]
            upstream_stale = any(state != 'completed' for state in dependency_states)
            secondary_id = step.get('config', {}).get('secondary_step_id') if step.get('operator') in {'merge', 'join'} else None
            secondary_changed = bool(secondary_id and output_table(lookup[secondary_id], step['config'].get('secondary_output_key', 'main')) != step.get('executed_secondary_id'))
            input_id = output_table(parent, step.get('config', {}).get('parent_output_key', 'main')) if parent else step['input_table_id']
            step['state'] = ('failed' if step.get('last_status') == 'failed' and step.get('last_version') == step['version'] else
                             'unexecuted' if not step['latest_table_id'] else
                             'pending' if step['version'] != step['executed_version'] else
                             'stale' if upstream_stale or secondary_changed or input_id != step['executed_input_id'] else 'completed')
            visiting.remove(step['step_id'])
            return step['state']
        for step in steps: visit(step)
        return steps

    async def list(self, user, workspace_id):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id)
            steps = self.states(await tx.steps(workspace_id))
            lookup = {s['step_id']: s for s in steps}
            items = []
            for step in steps:
                try:
                    await assert_step_sources(tx, user, workspace_id, self.ordered_steps(lookup, step['step_id']))
                except SourceUnavailable:
                    step = {**step, 'config': {}, 'last_error': '来源不可访问', 'restricted': True}
                items.append(step)
            return {'items': items}

    async def save(self, user, workspace_id, body, step_id=None):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id, True)
            steps = await tx.steps(workspace_id)
            lookup = {s['step_id']: s for s in steps}
            old = lookup.get(step_id)
            if step_id and not old: raise WorkspaceNotFound()
            if old and old['version'] != body['version']: raise WorkspaceVersionConflict()
            parent_id = body.get('parent_step_id')
            table_id = body.get('input_table_id')
            if bool(parent_id) == bool(table_id): raise WorkspaceInputError('请选择一个输入来源')
            if parent_id and parent_id not in lookup: raise WorkspaceNotFound()
            if table_id and not await tx.get_table(workspace_id, table_id): raise WorkspaceNotFound()
            if not body['title'].strip(): raise WorkspaceInputError('步骤名称不能为空')
            try: output_specs(body['config'])
            except ValueError as exc: raise WorkspaceInputError(str(exc)) from None
            # 端口删除前检查所有消费者；重命名允许，端口标识保持不变。
            available = {spec['key'] for spec in output_specs(body['config'])}
            for consumer in steps:
                cfg = consumer['config']
                if step_id and consumer['parent_step_id'] == step_id and cfg.get('parent_output_key', 'main') not in available:
                    raise WorkspaceInputError('输出仍被后续步骤使用，不能移除')
                if step_id and cfg.get('secondary_step_id') == step_id and cfg.get('secondary_output_key', 'main') not in available:
                    raise WorkspaceInputError('输出仍被后续步骤使用，不能移除')
            for ref, port in [(parent_id, body['config'].get('parent_output_key', 'main')),
                              (body['config'].get('secondary_step_id'), body['config'].get('secondary_output_key', 'main'))]:
                if ref and (ref not in lookup or port not in {s['key'] for s in output_specs(lookup[ref]['config'])}):
                    raise WorkspaceInputError('所选上游输出不存在')
            if body['operator'] in {'merge', 'join'}:
                other = body['config'].get('secondary_table_id')
                secondary_step = body['config'].get('secondary_step_id')
                if bool(other) == bool(secondary_step):
                    raise WorkspaceInputError('第二输入请选择固定快照或加工步骤之一')
                if secondary_step:
                    if not isinstance(secondary_step, str) or secondary_step not in lookup:
                        raise WorkspaceInputError('第二输入步骤不存在或不属于本工作区')
                elif not isinstance(other, str) or not await tx.get_table(workspace_id, other):
                    raise WorkspaceInputError('请选择本工作区内的第二张表快照')
            saved_id = step_id or str(uuid4())
            candidate = {**body, 'step_id': saved_id, 'parent_step_id': parent_id, 'input_table_id': table_id}
            ordered = self.ordered_steps({**lookup, saved_id: candidate}, saved_id)
            await assert_step_sources(tx, user, workspace_id, ordered)
            if body['operator'] == 'manual':
                from .workspace_manual import prepare_corrections
                input_id = output_table(lookup[parent_id], body['config'].get('parent_output_key', 'main')) if parent_id else table_id
                source = await tx.get_table(workspace_id, input_id)
                if not source: raise WorkspaceInputError('请先执行上游步骤，再进行人工修正')
                try:
                    body['config'] = prepare_corrections(body['config'], source['schema_json'],
                        await tx.rows(input_id, 0, source['row_count']), input_id, user['id'])
                except ValueError as exc:
                    raise WorkspaceInputError(str(exc)) from None
            return await tx.save_step(workspace_id, saved_id, body, table_id, parent_id, bool(old))

    async def history(self, user, workspace_id, step_id):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id)
            if not any(s['step_id'] == step_id for s in await tx.steps(workspace_id)): raise WorkspaceNotFound()
            runs = await tx.step_runs(workspace_id, step_id)
            for run in runs:
                try:
                    if run['config'].get('_is_preview') and (run['config'].get('secondary_step_id') or run['config'].get('secondary_table_id')) and not run['config'].get('_resolved_secondary_table_id'):
                        raise SourceUnavailable()
                    for ref in [run['input_table_id'], run.get('output_table_id'), run['config'].get('_resolved_secondary_table_id')]:
                        if ref: await assert_source_access(tx, user, workspace_id, ref)
                except SourceUnavailable:
                    run.update(config={}, error='来源不可访问，历史内容已隐藏', output_table_id=None)
            return {'items': runs}

    async def execute(self, user, workspace_id, step_id, preview=False, *, execution=None, batch_extract=None):
        """试跑即时返回；后台执行一次只提交一个步骤，并原子推进本轮进度。"""
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id, True)
            steps = execution['plan'] if execution else self.states(await tx.steps(workspace_id))
            lookup = {s['step_id']: s for s in steps}
            if step_id not in lookup: raise WorkspaceNotFound()
            chain = self.ordered_steps(lookup, step_id)
            if execution:
                chain = [lookup[step_id]]
            if preview and any(s['state'] != 'completed' for s in chain[:-1]):
                raise WorkspaceInputError('请先更新上游步骤后再试跑')
            for step in chain:
                if preview and step['step_id'] != step_id: continue
                if not preview and not execution and step['state'] == 'completed': continue
                parent = lookup.get(step['parent_step_id'])
                input_id = output_table(parent, step['config'].get('parent_output_key', 'main')) if parent else step['input_table_id']
                await assert_source_access(tx, user, workspace_id, input_id)
                source = await tx.get_table(workspace_id, input_id)
                if not source: raise WorkspaceInputError('输入快照已移除')
                sample_size = 3 if step['operator'] == 'extract' else 50
                rows = await tx.rows(input_id, 0, min(source['row_count'], sample_size) if preview else source['row_count'])
                secondary_id = None
                try:
                    if step['operator'] in {'merge', 'join'}:
                        from .workspace_operators import extended_transform
                        secondary_step = lookup.get(step['config'].get('secondary_step_id'))
                        secondary_id = output_table(secondary_step, step['config'].get('secondary_output_key', 'main')) if secondary_step else step['config'].get('secondary_table_id')
                        await assert_source_access(tx, user, workspace_id, secondary_id)
                        other = await tx.get_table(workspace_id, secondary_id)
                        if not other: raise ValueError('第二张输入表已移除')
                        secondary = (other['schema_json'], await tx.rows(other['table_id'], 0, min(other['row_count'], 50) if preview else other['row_count']))
                        columns, rows = extended_transform(source['schema_json'], rows, step['operator'], step['config'], secondary)
                    elif step['operator'] == 'extract':
                        from .workspace_ai import extract
                        workspace = await self._workspace(tx, user, workspace_id)
                        if batch_extract:
                            columns, rows = await batch_extract(step, source['schema_json'], rows, workspace['domain_id'])
                        else:
                            columns, rows = await extract(source['schema_json'], rows, step['config'], workspace['domain_id'])
                    else:
                        if step['operator'] == 'manual' and any('base_table_id' not in c for c in step['config'].get('corrections', [])):
                            raise ValueError('旧版人工修正缺少记录身份，请打开配置核对后重新保存')
                        columns, rows = transform(source['schema_json'], rows, step['operator'], {**step['config'], '_input_table_id': input_id})
                    outputs = build_outputs(columns, rows, step['config'])
                except (ValueError, TypeError, KeyError) as exc:
                    if preview:
                        await tx.record_preview(workspace_id, step, input_id, error=str(exc), secondary_id=secondary_id)
                        return {'failed': True, 'error': str(exc)}
                    await tx.record_step_run(workspace_id, step, input_id, None, str(exc), secondary_id=secondary_id)
                    if execution:
                        await tx.set_execution_status(execution['execution_id'], 'failed', str(exc))
                    return {'failed': True, 'error': str(exc), 'step_id': step['step_id']}
                if preview:
                    await assert_source_access(tx, user, workspace_id, input_id)
                    if secondary_id: await assert_source_access(tx, user, workspace_id, secondary_id)
                    previews = [dict(key=o['key'], name=o['name'], columns=o['columns'], rows=o['rows'][:50],
                                     row_count=len(o['rows']), warnings=[]) for o in outputs]
                    result = {**previews[0], 'outputs': previews, 'available_columns': columns,
                              'sample_size': sample_size, 'input_total': source['row_count']}
                    await tx.record_preview(workspace_id, step, input_id, result=result, secondary_id=secondary_id)
                    return result
                if execution:
                    # 锁定任务后检查取消；结果保存与进度前移作为同一次提交。
                    current = await tx.execution(workspace_id, execution['execution_id'], lock=True)
                    if current['next_step'] != execution['next_step'] or current['status'] != 'running':
                        raise WorkspaceInputError('执行进度已变化，请刷新执行记录')
                    if current['cancel_requested']:
                        await tx.set_execution_status(execution['execution_id'], 'cancelled')
                        return {'cancelled': True}
                output_map = {o['key']: dict(table_id=str(uuid4()), name=o['name']) for o in outputs}
                await assert_source_access(tx, user, workspace_id, input_id)
                if secondary_id: await assert_source_access(tx, user, workspace_id, secondary_id)
                for output in outputs:
                    output_id = output_map[output['key']]['table_id']
                    await tx.create_table(dict(table_id=output_id, workspace_id=workspace_id,
                        upload_id=source['upload_id'], source_kind=source['source_kind'],
                        source_ref={**source['source_ref'], 'processing': {
                            'parent_table_id': input_id, 'step_id': step['step_id'],
                            'execution_id': execution['execution_id'] if execution else None,
                            'operator': step['operator'], 'config': step['config'],
                            'secondary_table_id': secondary_id, 'outputs': output_map, 'output_key': output['key'],
                            'row_sources': {str(r['source_row']): r['_sources'] for r in output['rows'] if '_sources' in r}}},
                        title=step['title'] + ' · ' + output['name'], sheet_name='加工结果', header_row=1,
                        columns=output['columns'], warnings=[], idempotency_key=str(uuid4()),
                        request_hash=str(uuid4()), created_by=user['id']), output['rows'])
                output_id = output_map[outputs[0]['key']]['table_id']
                await tx.record_step_run(workspace_id, step, input_id, output_id, secondary_id=secondary_id, outputs=output_map)
                step['latest_table_id'] = output_id
                step['latest_outputs'] = output_map
                if execution:
                    await tx.advance_execution(execution['execution_id'], steps, execution['next_step'] + 1)
            return {'table_id': lookup[step_id]['latest_table_id'], 'outputs': lookup[step_id].get('latest_outputs', {})}
