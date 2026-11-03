"""W08/W10：行级依据、可复核的问题清单及只追加的审阅记录。"""
import hashlib
import json
from collections import Counter

from .workspace_steps import WorkspaceStepsService
from .workspace_service import WorkspaceInputError, WorkspaceNotFound
from .workspace_source_access import assert_source_access, SourceUnavailable


def issue_key(kind, row=None, column=None, extra=None):
    return hashlib.sha256(json.dumps([kind, row, column, extra], sort_keys=True).encode()).hexdigest()[:24]


def inspect_rows(columns, rows, key_fields=None):
    """空缺只是待核对提示；重复按完整行判断，冲突按用户选定业务键判断。"""
    issues = []
    ids = [c['column_id'] for c in columns]
    fields = key_fields or []
    if set(fields) - set(ids):
        raise WorkspaceInputError('问题检查的业务键字段不存在')
    seen, keys = {}, {}
    for ordinal, row in enumerate(rows):
        number, data = row['source_row'], row['data']
        def add(kind, message, column=None, extra=None):
            issues.append(dict(issue_key=issue_key(kind, number, column, extra), kind=kind,
                source_row=number, ordinal=ordinal, column_id=column, message=message, status='open'))
        for c in columns:
            if data.get(c['column_id']) is None or data.get(c['column_id']) == '':
                add('missing', f"{c['name']}为空，请核对是否允许空缺", c['column_id'])
        value = json.dumps([data.get(k) for k in ids], sort_keys=True, ensure_ascii=False)
        if value in seen:
            add('duplicate', f'与第 {seen[value]} 行内容完全相同')
        else:
            seen[value] = number
        if fields and all(data.get(f) is not None and data.get(f) != '' for f in fields):
            key = json.dumps([data.get(f) for f in fields], sort_keys=True)
            if key in keys and keys[key][1] != value:
                add('conflict', f'业务键与第 {keys[key][0]} 行相同，但其他字段不同', extra=fields)
            else:
                keys[key] = (number, value)
    return issues


class WorkspaceReviewsService(WorkspaceStepsService):
    async def inspect(self, user, workspace_id, table_id, key_fields=None, offset=0, limit=100):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id)
            table = await tx.get_table(workspace_id, table_id)
            if not table: raise WorkspaceNotFound()
            try:
                await assert_source_access(tx, user, workspace_id, table_id)
            except SourceUnavailable:
                # 不泄露断链所对应的文件名、正文或原文 ID。
                item = dict(issue_key='source_unavailable', kind='source_unavailable', status='open',
                            message='来源不存在或无权访问，请恢复引用或联系资料负责人')
                return {'items': [item], 'total': 1, 'counts': {'source_unavailable': 1}, 'restricted': True, 'reviews': []}
            rows = await tx.rows(table_id, 0, table['row_count'])
            issues = inspect_rows(table['schema_json'], rows, key_fields)
            for failure in await tx.source_failures(workspace_id, table_id):
                issues.append(dict(issue_key=issue_key('execution_failed', extra=[failure['step_id'], failure['config_version']]),
                    kind='execution_failed', status='open', message=failure['error'], step_id=failure['step_id']))
            for warning in table.get('warnings_json') or []:
                issues.append(dict(issue_key=issue_key('import_warning', extra=warning), kind='import_warning',
                    status='open', message=str(warning)))
            reviews = await tx.reviews(workspace_id, table_id)
            latest = {r['issue_key']: r for r in reviews if r['kind'] == 'issue'}
            for item in issues:
                review = latest.get(item['issue_key'])
                if review:
                    item.update(status='open' if review['action'] == 'reopened' else review['action'],
                                note=review['note'], reviewed_by=review['created_by'])
            return {'items': issues[offset:offset + limit], 'total': len(issues),
                    'counts': dict(Counter(i['kind'] for i in issues)),
                    'open_count': sum(i['status'] == 'open' for i in issues),
                    'reviews': reviews[-100:], 'restricted': False}

    async def review(self, user, workspace_id, table_id, body):
        # 问题由服务端重算，不能借接口凭空写入不存在的问题或伪造修改人。
        report = await self.inspect(user, workspace_id, table_id, body.get('key_fields'), limit=2000000)
        issue = next((i for i in report['items'] if i['issue_key'] == body['issue_key']), None)
        if not issue or report['restricted']:
            raise WorkspaceInputError('问题不存在或来源不可访问，请刷新后再处理')
        if not body['note'].strip(): raise WorkspaceInputError('请填写核对说明')
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id, True)
            await assert_source_access(tx, user, workspace_id, table_id)
            return await tx.add_review(workspace_id, table_id, 'issue', body['issue_key'], body['action'],
                body['note'].strip(), {'kind': issue['kind'], 'source_row': issue.get('source_row'),
                                     'column_id': issue.get('column_id')}, user['id'])

    async def lineage(self, user, workspace_id, table_id, row_number):
        async with self._db.transaction() as tx:
            await self.access(tx, user, workspace_id)
            await assert_source_access(tx, user, workspace_id, table_id)
            nodes, origins, corrections, seen = [], [], [], set()

            async def visit(tid, number, depth=0):
                key = (tid, number)
                if key in seen: return
                if depth >= 100 or len(seen) >= 1000:
                    raise WorkspaceInputError('依据链超过查看上限，请从中间步骤查看')
                seen.add(key)
                table = await tx.get_table(workspace_id, tid)
                row = await tx.source_row(tid, number) if table else None
                if not table or not row:
                    nodes.append({'table_id': tid, 'source_row': number, 'broken': True})
                    return
                ref = table['source_ref']
                p = ref.get('processing') or {}
                nodes.append({'table_id': tid, 'title': table['title'], 'source_row': number, 'operator': p.get('operator')})
                corrections.extend(r for r in await tx.reviews(workspace_id, tid)
                                   if r['kind'] == 'correction' and r['detail'].get('source_row') == number)
                if p:
                    # 新快照保存精确行映射；普通逐行算子沿用原行号。
                    refs = p.get('row_sources', {}).get(str(number))
                    if refs is None and p.get('operator') in {'merge', 'join', 'sections'}:
                        nodes[-1]['broken'] = True
                        nodes[-1]['message'] = '旧结果缺少行映射，无法推断具体原行，请重新执行生成依据'
                        return
                    for origin in refs or [{'side': 'left', 'row': number}]:
                        parent = p.get('secondary_table_id') if origin['side'] == 'right' else p.get('parent_table_id')
                        await visit(parent, origin['row'], depth + 1)
                else:
                    origins.append({'table_id': tid, 'source_row': number, 'kind': table['source_kind'],
                        'file_name': table.get('file_name'), 'sheet_name': table['sheet_name'],
                        'document_id': row['data'].get('c4') if table['source_kind'] == 'kb' else None,
                        'document_name': row['data'].get('c3') if table['source_kind'] == 'kb' else None,
                        'columns': table['schema_json'], 'data': row['data']})
            await visit(table_id, row_number)
            table = await tx.get_table(workspace_id, table_id)
            row = await tx.source_row(table_id, row_number)
            if not row: raise WorkspaceNotFound()
            evidence = [{'field': c['name'], 'text': row['data'].get(c['column_id'])}
                        for c in table['schema_json'] if c['name'].endswith('_依据')]
            return {'nodes': nodes, 'origins': origins, 'corrections': corrections, 'evidence': evidence}
