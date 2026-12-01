"""Tests for POST /api/v1/tasks/{task_id}/retry（单任务重放，含 BUG-18）.

BUG-18（2026-12-01 生产实测）：重排清零 attempt_count 但残留历史
agent_llm_attempts 行，worker 以 attempt_no = attempt_count+1 从 1 重新
编起撞 (task_id, attempt_no) 唯一键 → 安全网 fail 白烧重试次数直落死信。
本文件锁定：重排 UPDATE 与清 attempt 行在同一事务（同一连接）内执行。
"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from llm_service.api.tasks import retry_task


class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    async def fetchall(self):
        return self._rows


class _FakeConnection:
    def __init__(self, db):
        self._db = db

    async def execute(self, sql, params):
        if sql.startswith("DELETE FROM agent_llm_attempts"):
            self._db.deletes.append(list(params))
            return _FakeCursor([])
        self._db.txn_statements.append((sql, params))
        return _FakeCursor([])


class _FakePool:
    def __init__(self, db):
        self._db = db

    def connection(self):
        return self._Ctx(self._db)

    class _Ctx:
        def __init__(self, db):
            self._db = db

        async def __aenter__(self):
            return _FakeConnection(self._db)

        async def __aexit__(self, *exc):
            return None


class _FakeDB:
    """Dispatches the guard SELECT; records transactional UPDATE/DELETE."""

    def __init__(self, task=None):
        self._task = dict(task) if task else None
        self.txn_statements = []
        self.deletes = []
        self.pool = _FakePool(self)

    async def fetchone(self, sql, params):
        assert sql.startswith("SELECT id, status, attempt_count, max_attempts"), sql
        return dict(self._task) if self._task else None


class _FakeBus:
    def __init__(self):
        self.events = []

    async def emit(self, task_id, event_type, message):
        self.events.append((task_id, event_type, message))


def _request(db, bus):
    return SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(db=db, llm_service=SimpleNamespace(_bus=bus))
        ),
    )


@pytest.fixture
def bus():
    return _FakeBus()


pytestmark = pytest.mark.asyncio


async def test_retry_requeues_and_clears_attempts_in_one_txn(bus):
    db = _FakeDB({"id": "t1", "status": "dead_letter",
                  "attempt_count": 3, "max_attempts": 3})
    out = await retry_task("t1", _request(db, bus))
    assert out == {"success": True, "data": {"task_id": "t1", "status": "queued"}}
    # BUG-18：UPDATE 与 DELETE 同一连接（同事务）执行
    assert len(db.txn_statements) == 1
    sql, params = db.txn_statements[0]
    assert "SET status = 'queued', attempt_count = 0" in sql
    assert "started_at = NULL" in sql and "lease_expires_at = NULL" in sql
    assert db.deletes == [["t1"]]
    assert bus.events == [("t1", "submitted", "task retried")]


async def test_retry_rejects_non_retryable_status(bus):
    db = _FakeDB({"id": "t1", "status": "succeeded",
                  "attempt_count": 1, "max_attempts": 2})
    with pytest.raises(HTTPException) as exc_info:
        await retry_task("t1", _request(db, bus))
    assert exc_info.value.status_code == 400
    assert db.deletes == [] and db.txn_statements == []


async def test_retry_missing_task_404(bus):
    db = _FakeDB(None)
    with pytest.raises(HTTPException) as exc_info:
        await retry_task("t-missing", _request(db, bus))
    assert exc_info.value.status_code == 404
