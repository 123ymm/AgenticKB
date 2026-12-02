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
    def __init__(self, rows, rowcount=1):
        self._rows = rows
        self.rowcount = rowcount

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
        return _FakeCursor([], rowcount=self._db.update_rowcount)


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
    """Dispatches the guard SELECT; records transactional UPDATE/DELETE.

    ``update_rowcount`` 模拟事务内 UPDATE 的命中数：1=正常重放；
    0=预检与提交之间状态漂移（BUG-18 评审发现的单任务侧竞态）。
    """

    def __init__(self, task=None, update_rowcount=1):
        self._task = dict(task) if task else None
        self.update_rowcount = update_rowcount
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


async def test_retry_state_drift_409_no_delete(bus):
    """评审补丁（BUG-18 单任务侧竞态）：预检 SELECT 看到可重试状态，但
    提交时任务已漂移（如被 worker 认领为 running）——UPDATE 带状态守卫
    rowcount=0 → 409 拒绝重放，**不删**该任务正在累积的 attempt 记录、
    不 emit 事件（与批量侧 UPDATE RETURNING 圈定同语义）。"""
    db = _FakeDB({"id": "t1", "status": "dead_letter",
                  "attempt_count": 3, "max_attempts": 3}, update_rowcount=0)
    with pytest.raises(HTTPException) as exc_info:
        await retry_task("t1", _request(db, bus))
    assert exc_info.value.status_code == 409
    # 守卫 UPDATE 执行了（且 SQL 携带状态守卫），DELETE 没执行
    assert len(db.txn_statements) == 1
    sql, params = db.txn_statements[0]
    assert "AND status = ANY(%s)" in sql
    assert params[-1] == ["failed", "dead_letter", "cancelled"]
    assert db.deletes == []
    assert bus.events == []


async def test_retry_update_guard_covers_retryable_statuses(bus):
    """守卫集=预检集（同 _RETRYABLE_STATUSES），SQL 上逐字锁定防漂移。"""
    db = _FakeDB({"id": "t1", "status": "cancelled",
                  "attempt_count": 2, "max_attempts": 3})
    out = await retry_task("t1", _request(db, bus))
    assert out["data"]["status"] == "queued"
    sql, _ = db.txn_statements[0]
    assert "AND status = ANY(%s)" in sql
