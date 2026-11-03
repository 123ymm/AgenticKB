"""工作区首次交付：校验快照并创建私有表格草稿，不改写既有制品。"""
from .workspace_steps import WorkspaceStepsService
from .workspace_service import WorkspaceNotFound, WorkspaceInputError
from .workspace_source_access import assert_source_access


def prepare_delivery(source, rows):
    columns = [{**c, 'type': 'float' if c['type'] == 'number' else c['type']}
               for c in source['schema_json']]
    names = [c['name'].strip() for c in columns]
    if not names or any(not name for name in names) or len(set(names)) != len(names):
        raise WorkspaceInputError('输出字段名称不能为空或重复')
    for column, name in zip(columns, names):
        column['name'] = name
        if column['type'] not in {'text', 'float', 'bool', 'date'}:
            raise WorkspaceInputError('输出含不支持的字段类型')
    # 工作区使用字段 ID；制品使用字段名。保持原始值及物理行号。
    result = [dict(source_row=r['source_row'], data={
        c['name']: r['data'].get(c['column_id']) for c in columns
    }) for r in rows]
    return columns, result


class WorkspaceDeliveryService(WorkspaceStepsService):
    async def deliver(self, user, workspace_id, table_id, title, preview=True):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id, True)
            await assert_source_access(tx, user, workspace_id, table_id)
            source = await tx.get_table(workspace_id, table_id)
            if not source: raise WorkspaceNotFound()
            delivery = source['source_ref'].get('artifact_delivery')
            if delivery:
                if delivery['created_by'] != user['id']:
                    raise WorkspaceInputError('此结果已由其他用户交付，请联系交付人查看草稿')
                return {'artifact_id': delivery['artifact_id'], 'already_delivered': True}
            step_id = source['source_ref'].get('processing', {}).get('step_id')
            if step_id and await tx.delivered_step(workspace_id, step_id, source['source_ref'].get('processing', {}).get('output_key', 'main')):
                raise WorkspaceInputError('此加工步骤已交付制品；更新已有制品的能力尚未开放，请前往原制品处理')
            steps = self.states(await tx.steps(workspace_id))
            if any((s['latest_table_id'] == table_id or any(o['table_id'] == table_id for o in (s.get('latest_outputs') or {}).values())) and s['state'] != 'completed' for s in steps):
                raise WorkspaceInputError('当前结果待更新，请先更新加工步骤')
            rows = await tx.rows(table_id, 0, source['row_count'])
            columns, rows = prepare_delivery(source, rows)
            if not rows: raise WorkspaceInputError('结果表为空，不能创建制品草稿')
            if preview:
                return {'columns': columns, 'rows': rows[:20], 'row_count': len(rows),
                        'owner_user_id': user['id'], 'warnings': source['warnings_json']}
            title = title.strip()
            if not title or len(title) > 200: raise WorkspaceInputError('制品名称不能为空且不能超过 200 字')
            artifact_id = await tx.create_artifact_draft(workspace_id, source, columns, rows, title, user['id'])
            return {'artifact_id': artifact_id, 'already_delivered': False}
