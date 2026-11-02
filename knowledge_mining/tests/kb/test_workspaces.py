"""工作区分层后的权限、冲突、事务与 HTTP 契约。"""
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from knowledge_mining.mining.kb.routes import workspaces as ws
from knowledge_mining.mining.kb.services import workspace_service as services
from knowledge_mining.mining.kb.db_workspaces import WorkspaceDB, WorkspaceSession


@pytest.fixture
def setup_service(monkeypatch):
    monkeypatch.setattr(services, "resolve_domain", lambda domain: {})
    tx = AsyncMock()
    tx.domain_role.return_value = "member"
    tx.get.return_value = {
        "workspace_id": "w", "domain_id": "d", "owner_user_id": "u",
        "version": 3, "status": "active",
    }
    events = []
    @asynccontextmanager
    async def transaction():
        events.append("begin")
        try:
            yield tx
        except Exception:
            events.append("rollback")
            raise
        else:
            events.append("commit")
    db = MagicMock()
    db.transaction = transaction
    return services.WorkspaceService(db), tx, events


def test_title_validation():
    with pytest.raises(ValidationError):
        ws.Metadata(title="   ")
    assert ws.Metadata(title="  电源模块  ").title == "电源模块"


@pytest.mark.asyncio
async def test_revoked_domain_denied(setup_service):
    service, tx, events = setup_service
    tx.domain_role.return_value = None
    with pytest.raises(services.WorkspaceNotFound):
        await service.get_workspace({"id": "u"}, "w")
    assert events == ["begin", "rollback"]


@pytest.mark.asyncio
async def test_non_owner_cannot_discover_workspace(setup_service):
    service, tx, _ = setup_service
    with pytest.raises(services.WorkspaceNotFound):
        await service.get_workspace({"id": "other"}, "w")


@pytest.mark.asyncio
@pytest.mark.parametrize("version,status,error", [
    (2, "active", services.WorkspaceVersionConflict),
    (3, "archived", services.WorkspaceArchived),
])
async def test_failed_edit_does_not_write(setup_service, version, status, error):
    service, tx, events = setup_service
    tx.get.return_value["status"] = status
    with pytest.raises(error):
        await service.edit_workspace({"id": "u"}, "w", "名称", "", version)
    tx.get.assert_awaited_once_with("w", for_update=True)
    tx.update_metadata.assert_not_awaited()
    assert events == ["begin", "rollback"]


@pytest.mark.asyncio
async def test_edit_uses_one_transaction(setup_service):
    service, tx, events = setup_service
    async def update(*args):
        assert events == ["begin"]
        return {"version": 4}
    tx.update_metadata.side_effect = update
    assert await service.edit_workspace({"id": "u"}, "w", "名称", "", 3) == {"version": 4}
    assert events == ["begin", "commit"]


@pytest.mark.asyncio
@pytest.mark.parametrize("action,archived", [("archive", True), ("restore", False)])
async def test_status_transition(setup_service, action, archived):
    service, tx, _ = setup_service
    await service.change_status({"id": "u"}, "w", action, 3)
    tx.get.assert_awaited_once_with("w", for_update=True)
    tx.set_archived.assert_awaited_once_with("w", archived, "u")


@pytest.mark.asyncio
async def test_repository_session_rolls_back():
    pool, conn = MagicMock(), MagicMock()
    pool.connection.return_value.__aenter__ = AsyncMock(return_value=conn)
    transaction = conn.transaction.return_value
    async with WorkspaceDB(pool).transaction() as tx:
        assert isinstance(tx, WorkspaceSession)
    transaction.__aexit__.assert_awaited_once_with(None, None, None)
    transaction.__aexit__.reset_mock()
    with pytest.raises(ValueError):
        async with WorkspaceDB(pool).transaction():
            raise ValueError("失败")
    assert transaction.__aexit__.call_args.args[0] is ValueError


@pytest.mark.parametrize("exc,status,detail", [
    (services.WorkspaceNotFound(), 404, "workspace_not_found"),
    (services.WorkspaceVersionConflict(), 409, "workspace_version_conflict"),
    (services.WorkspaceArchived(), 409, "workspace_archived"),
])
def test_route_translates_business_errors(exc, status, detail):
    app = FastAPI()
    app.include_router(ws.router)
    service = AsyncMock()
    service.edit_workspace.side_effect = exc
    app.dependency_overrides[ws.current_user] = lambda: {"id": "u"}
    app.dependency_overrides[ws.get_workspace_service] = lambda: service
    with TestClient(app) as client:
        response = client.patch("/api/workspaces/w", json={"title": "名称", "version": 3})
    assert response.status_code == status
    assert response.json() == {"detail": detail}
    service.edit_workspace.assert_awaited_once_with({"id": "u"}, "w", "名称", "", 3)
