"""W07 回归：验证失败恢复的调用次数与冻结输入，不调用真实模型。"""
from contextlib import asynccontextmanager
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from knowledge_mining.mining.kb.services.workspace_executions import (
    ExecutionCancelled, WorkspaceExecutionsService, extraction_batches,
)
from knowledge_mining.mining.kb.services.workspace_service import WorkspaceInputError
from knowledge_mining.mining.kb.services.workspace_steps import WorkspaceStepsService


def rows(n):
    return [{'source_row': i + 1, 'data': {'body': f'资料{i}'}} for i in range(n)]


class MemoryDB:
    def __init__(self):
        self.job = dict(execution_id='run', workspace_id='ws', status='queued',
                        cancel_requested=False, created_by='u', next_step=0, plan=[], attempts=1)
        self.batches = {}
        self.records = []

    @asynccontextmanager
    async def transaction(self):
        yield self

    async def execution(self, *args, **kwargs):
        return deepcopy(self.job)

    async def execution_batch(self, run, step, index):
        return deepcopy(self.batches.get((step, index)))

    async def save_execution_batch(self, run, step, index, result):
        self.batches[(step, index)] = deepcopy(result)

    async def set_execution_status(self, run, status, error=None):
        self.job.update(status=status, error=error)

    async def execution_user(self, user_id):
        return {'id': user_id, 'status': 'active'}

    async def advance_execution(self, run, plan, next_step):
        self.job.update(plan=deepcopy(plan), next_step=next_step)


def service(db):
    svc = WorkspaceExecutionsService(db)
    svc.access = AsyncMock()
    return svc


def test_batch_limits_preserve_order_and_do_not_drop_rows():
    source = rows(45)
    batches = list(extraction_batches(source, 'body'))
    assert list(map(len, batches)) == [20, 20, 5]
    assert [r for batch in batches for r in batch] == source
    source[0]['data']['body'] = 'x' * 60000
    source[1]['data']['body'] = 'y' * 60000
    assert len(list(extraction_batches(source, 'body'))[0]) == 1


def test_oversized_single_row_reports_actionable_error():
    with pytest.raises(ValueError, match='单行正文'):
        list(extraction_batches([{'data': {'body': 'x' * 100001}}], 'body'))


@pytest.mark.asyncio
async def test_ai_failure_retry_skips_saved_batches(monkeypatch):
    db, calls = MemoryDB(), []
    fail = True

    async def extract(columns, batch, config, domain):
        nonlocal fail
        calls.append(batch[0]['source_row'])
        if batch[0]['source_row'] == 21 and fail:
            fail = False
            raise ValueError('模型失败')
        return columns, batch

    monkeypatch.setattr('knowledge_mining.mining.kb.services.workspace_ai.extract', extract)
    step = {'step_id': 'a', 'config': {'field': 'body'}}
    svc = service(db)
    with pytest.raises(ValueError):
        await svc.extract_batches(db.job, step, [], rows(45), 'generic')
    # 模拟页面关闭和服务重建，完全依赖仓储中已保存的检查点。
    _, result = await service(db).extract_batches(db.job, step, [], rows(45), 'generic')
    assert calls == [1, 21, 21, 41]
    assert result == rows(45)


@pytest.mark.asyncio
async def test_cancel_between_batches_then_continue_reuses_completed_batch(monkeypatch):
    db, calls = MemoryDB(), []

    async def extract(columns, batch, config, domain):
        calls.append(batch[0]['source_row'])
        if len(calls) == 1:
            db.job['cancel_requested'] = True
        return columns, batch

    monkeypatch.setattr('knowledge_mining.mining.kb.services.workspace_ai.extract', extract)
    step = {'step_id': 'a', 'config': {'field': 'body'}}
    with pytest.raises(ExecutionCancelled):
        await service(db).extract_batches(db.job, step, [], rows(25), 'generic')
    assert calls == [1]
    db.job['cancel_requested'] = False
    await service(db).extract_batches(db.job, step, [], rows(25), 'generic')
    assert calls == [1, 21]


@pytest.mark.asyncio
async def test_worker_resumes_at_saved_step_after_restart():
    db = MemoryDB()
    db.job.update(status='running', next_step=1,
                  plan=[{'step_id': 'a', 'reuse': False}, {'step_id': 'b', 'reuse': False}])
    svc, calls = service(db), []

    async def execute(user, workspace, step, **kwargs):
        calls.append(step)
        job = kwargs['execution']
        await db.advance_execution('run', job['plan'], job['next_step'] + 1)
        return {}

    svc.execute = execute
    await svc.run('ws', 'run')
    assert calls == ['b']
    assert db.job['status'] == 'completed'


@pytest.mark.asyncio
async def test_unexpected_failure_retains_progress_and_is_visible():
    db = MemoryDB()
    db.job.update(next_step=1, plan=[{'step_id': 'a', 'reuse': False}, {'step_id': 'b', 'reuse': False}])
    svc = service(db)
    svc.execute = AsyncMock(side_effect=RuntimeError('internal detail'))
    await svc.run('ws', 'run')
    assert db.job['status'] == 'failed'
    assert db.job['next_step'] == 1
    assert 'internal detail' not in db.job['error']


@pytest.mark.asyncio
async def test_cancel_queued_execution_does_not_call_operator():
    db = MemoryDB()
    db.job['cancel_requested'] = True
    svc = service(db)
    svc.execute = AsyncMock()
    await svc.run('ws', 'run')
    svc.execute.assert_not_called()
    assert db.job['status'] == 'cancelled'


@pytest.mark.asyncio
@pytest.mark.parametrize('mode,reuse', [('update', True), ('rerun', False)])
async def test_submission_freezes_config_and_rerun_does_not_skip_completed_steps(mode, reuse):
    db = MemoryDB()
    step = dict(step_id='a', title='筛选', operator='filter', config={'field': 'body'},
                version=1, executed_version=1, parent_step_id=None, input_table_id='source',
                executed_input_id='source', latest_table_id='out')
    db.execution_by_key = AsyncMock(return_value=None)
    db.active_execution = AsyncMock(return_value=None)
    db.steps = AsyncMock(return_value=[deepcopy(step)])

    async def create(run, ws, target, user, key, run_mode, plan):
        db.job.update(plan=deepcopy(plan), mode=run_mode)
        return db.job

    db.create_execution = create
    await service(db).submit({'id': 'u'}, 'ws', 'a', 'key', mode)
    step['config']['field'] = 'changed'
    assert db.job['plan'][0]['config']['field'] == 'body'
    assert db.job['plan'][0]['reuse'] is reuse


@pytest.mark.asyncio
async def test_duplicate_submission_reuses_execution_and_rejects_key_conflict():
    db = MemoryDB()
    db.execution_by_key = AsyncMock(return_value={**db.job, 'target_step_id': 'a', 'mode': 'update'})
    db.create_execution = AsyncMock()
    svc = service(db)
    result = await svc.submit({'id': 'u'}, 'ws', 'a', 'same-key')
    assert result['execution_id'] == 'run'
    db.create_execution.assert_not_called()
    with pytest.raises(WorkspaceInputError):
        await svc.submit({'id': 'u'}, 'ws', 'a', 'same-key', 'rerun')


def executable_db():
    db = MemoryDB()
    step = dict(step_id='a', title='保留正文', operator='select', config={'columns': ['body']},
                version=1, executed_version=0, parent_step_id=None, input_table_id='source',
                executed_input_id=None, latest_table_id=None, reuse=False)
    source = dict(table_id='source', row_count=80, schema_json=[{'column_id': 'body', 'name': '正文', 'type': 'text'}],
                  upload_id=None, source_kind='kb', source_ref={})
    db.job.update(status='running', plan=[step])
    db.steps = AsyncMock(return_value=[deepcopy(step)])
    db.get_table = AsyncMock(return_value=source)
    db.rows = AsyncMock(side_effect=lambda table, offset, limit: rows(80)[offset:offset + limit])
    db.create_table = AsyncMock()
    db.record_step_run = AsyncMock()
    db.record_preview = AsyncMock()
    svc = WorkspaceStepsService(db)
    svc.access = AsyncMock()
    return db, svc


@pytest.mark.asyncio
async def test_preview_reads_sample_and_persists_without_changing_formal_outputs():
    db, svc = executable_db()
    result = await svc.execute({'id': 'u'}, 'ws', 'a', preview=True)
    assert result['input_total'] == 80
    assert result['row_count'] == 50
    db.rows.assert_awaited_once_with('source', 0, 50)
    db.create_table.assert_not_called()
    db.record_step_run.assert_not_called()
    assert db.record_preview.call_args.kwargs['result'] == result


@pytest.mark.asyncio
async def test_formal_execution_saves_result_and_advances_frozen_plan():
    db, svc = executable_db()
    result = await svc.execute({'id': 'u'}, 'ws', 'a', execution=deepcopy(db.job))
    assert db.job['next_step'] == 1
    assert db.job['plan'][0]['latest_table_id'] == result['table_id']
    metadata, saved_rows = db.create_table.call_args.args
    assert len(saved_rows) == 80
    assert metadata['source_ref']['processing']['execution_id'] == 'run'
    assert db.record_step_run.await_count == 1
    db.steps.assert_not_called()  # 执行使用本轮冻结配置，不能重新读取当前编辑中的配置。


@pytest.mark.asyncio
async def test_cancel_before_result_commit_does_not_publish_snapshot():
    db, svc = executable_db()
    db.job['cancel_requested'] = True
    result = await svc.execute({'id': 'u'}, 'ws', 'a', execution=deepcopy(db.job))
    assert result == {'cancelled': True}
    assert db.job['status'] == 'cancelled'
    assert db.job['next_step'] == 0
    db.create_table.assert_not_called()
    db.record_step_run.assert_not_called()


@pytest.mark.asyncio
async def test_failed_preview_keeps_error_without_advancing_step():
    db, svc = executable_db()
    db.steps.return_value[0]['config'] = {'columns': ['missing']}
    result = await svc.execute({'id': 'u'}, 'ws', 'a', preview=True)
    assert result['failed']
    assert db.record_preview.call_args.kwargs['error'] == result['error']
    db.record_step_run.assert_not_called()
