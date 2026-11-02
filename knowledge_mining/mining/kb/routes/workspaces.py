"""工作区 HTTP 接口：请求校验、依赖注入和业务错误翻译。"""
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from knowledge_mining.mining.kb.auth import current_user
from knowledge_mining.mining.kb.deps import get_workspace_service
from knowledge_mining.mining.kb.services.workspace_service import (
    WorkspaceService, WorkspaceNotFound, WorkspaceVersionConflict, WorkspaceArchived,
)

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


class Metadata(BaseModel):
    """创建与编辑共用的名称和用途；名称去除首尾空白后不能为空。"""
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=4000)

    @field_validator("title")
    @classmethod
    def trim_title(cls, value):
        if not value.strip():
            raise ValueError("名称不能为空")
        return value.strip()


class Create(Metadata):
    """创建请求：指定知识域，服务层将当前登录用户设为负责人。"""
    domain_id: str = Field(min_length=1, max_length=128)


class Edit(Metadata):
    """编辑请求：version 为读取时的版本；description 未传时按空字符串保存。"""
    version: int = Field(ge=1)


class Version(BaseModel):
    """归档/恢复请求：携带读取时的版本号，避免基于旧状态执行操作。"""
    version: int = Field(ge=1)



@contextmanager
def _map_errors():
    """将业务异常转换成 HTTP 错误，保持服务层不依赖 FastAPI。

    不存在或无权查看统一返回 404；版本过期和编辑已归档工作区返回 409。
    请求字段格式或长度不合法时，由 FastAPI/Pydantic 在调用接口前返回 422。
    """
    try:
        yield
    except WorkspaceNotFound:
        raise HTTPException(404, "workspace_not_found") from None
    except WorkspaceVersionConflict:
        raise HTTPException(409, "workspace_version_conflict") from None
    except WorkspaceArchived:
        raise HTTPException(409, "workspace_archived") from None


@router.get("")
async def list_workspaces(domain_id: str,
                          status: str = Query("active", pattern="^(active|archived)$"),
                          q: str = Query("", max_length=100),
                          offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                          user=Depends(current_user),
                          svc: WorkspaceService = Depends(get_workspace_service)):
    """查询指定域内可见的工作区，返回 {items: [...]}。

    status 默认 active，可切换为 archived；q 按名称做不区分大小写的子串搜索。
    offset/limit 控制分页（默认 50 条，最多 100 条），按最近更新优先排列。
    普通用户须绑定该域，仅看自己负责的工作区；域管理员可看本域全部，
    站点管理员可跨域管理。域不存在、未启用或无访问权限时返回 404。
    """
    with _map_errors():
        return await svc.list_workspaces(user, domain_id, status, q, offset, limit)


@router.post("", status_code=201)
async def create_workspace(body: Create, user=Depends(current_user),
                           svc: WorkspaceService = Depends(get_workspace_service)):
    """创建工作区登记，成功返回 201 和新工作区记录。

    使用指定域、名称和用途，负责人为当前用户，初始状态 active、版本号 1。
    普通用户须绑定目标域；站点管理员可跨域创建。域不可访问时返回 404。
    当前仅创建登记信息，尚不创建流程图、运行结果或知识制品。
    """
    with _map_errors():
        return await svc.create_workspace(user, body.domain_id, body.title, body.description)


@router.get("/{workspace_id}")
async def get_workspace(workspace_id: str, user=Depends(current_user),
                        svc: WorkspaceService = Depends(get_workspace_service)):
    """读取单个工作区的登记信息，包括状态及后续写操作需要的 version。

    负责人（须仍有域绑定）、本域管理员及站点管理员可读，已归档记录也可读。
    工作区不存在或用户无权访问时统一返回 404，避免泄露记录是否存在。
    """
    with _map_errors():
        return await svc.get_workspace(user, workspace_id)


@router.patch("/{workspace_id}")
async def edit_workspace(workspace_id: str, body: Edit, user=Depends(current_user),
                         svc: WorkspaceService = Depends(get_workspace_service)):
    """修改工作区名称和用途，返回更新后的记录；成功时 version 自增 1。

    仅负责人及有权限的管理员可操作，且工作区必须处于 active 状态。
    客户端提交读取时的 version；服务层在同一事务中锁行、检查并更新。
    版本已过期或工作区已归档返回 409，无访问权限或记录不存在返回 404。
    此接口要求提供 title；description 未传会清空用途，并非保留原值。
    """
    with _map_errors():
        return await svc.edit_workspace(user, workspace_id, body.title, body.description, body.version)


@router.post("/{workspace_id}/{action}")
async def change_status(workspace_id: str, action: str, body: Version,
                        user=Depends(current_user),
                        svc: WorkspaceService = Depends(get_workspace_service)):
    """归档或恢复工作区，返回更新后的记录；成功时 version 自增 1。

    action=archive：设为 archived，并记录归档时间和操作者；
    action=restore：设为 active，并清空归档时间和操作者。
    仅负责人及有权限的管理员可操作，必须提交读取时的 version。
    版本冲突返回 409；未知 action、无访问权限或记录不存在返回 404。
    当前重复执行同一动作仍会更新版本；归档不会删除工作区或修改知识制品。
    """
    if action not in {"archive", "restore"}:
        raise HTTPException(404)
    with _map_errors():
        return await svc.change_status(user, workspace_id, action, body.version)
