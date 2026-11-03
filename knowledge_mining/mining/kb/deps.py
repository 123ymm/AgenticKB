"""FastAPI dependencies for KB routes."""
from __future__ import annotations

from fastapi import Request

from knowledge_mining.mining.kb.db import KbDB
from knowledge_mining.mining.kb.services.kb_service import KbService


async def get_kb_db(request: Request) -> KbDB:
    return KbDB(request.app.state.pg_pool)


async def get_workspace_db(request: Request):
    """复用应用连接池构造工作区仓储，每次业务操作自行开启事务。"""
    from knowledge_mining.mining.kb.db_workspaces import WorkspaceDB
    return WorkspaceDB(request.app.state.pg_pool)


async def get_workspace_service(request: Request):
    """将仓储注入工作区服务，路由只依赖服务层。"""
    from knowledge_mining.mining.kb.services.workspace_service import WorkspaceService
    return WorkspaceService(await get_workspace_db(request))


async def get_workspace_excel_service(request: Request):
    """组装工作区 Excel 输入服务：仓储、对象存储与 source 桶在组合根注入。"""
    from knowledge_mining.mining.kb.db_workspace_sources import WorkspaceSourcesDB
    from knowledge_mining.mining.kb.services.workspace_excel_service import (
        WorkspaceExcelService,
    )

    config = request.app.state.object_store_config
    return WorkspaceExcelService(
        WorkspaceSourcesDB(request.app.state.pg_pool),
        request.app.state.object_store,
        f"{config.bucket_prefix}source",
    )


async def get_workspace_steps_service(request: Request):
    from knowledge_mining.mining.kb.db_workspace_sources import WorkspaceSourcesDB
    from knowledge_mining.mining.kb.services.workspace_steps import WorkspaceStepsService
    return WorkspaceStepsService(WorkspaceSourcesDB(request.app.state.pg_pool))


async def get_workspace_reviews_service(request: Request):
    """组合行级依据与审阅服务；沿用工作区授权和来源仓储。"""
    from knowledge_mining.mining.kb.db_workspace_sources import WorkspaceSourcesDB
    from knowledge_mining.mining.kb.services.workspace_reviews import WorkspaceReviewsService
    return WorkspaceReviewsService(WorkspaceSourcesDB(request.app.state.pg_pool))


async def get_workspace_executions_service(request: Request):
    """执行编排与步骤服务共用连接池，任务生命周期由应用后台 worker 管理。"""
    from knowledge_mining.mining.kb.db_workspace_sources import WorkspaceSourcesDB
    from knowledge_mining.mining.kb.services.workspace_executions import WorkspaceExecutionsService
    return WorkspaceExecutionsService(WorkspaceSourcesDB(request.app.state.pg_pool))


async def get_workspace_delivery_service(request: Request):
    from knowledge_mining.mining.kb.db_workspace_sources import WorkspaceSourcesDB
    from knowledge_mining.mining.kb.services.workspace_delivery import WorkspaceDeliveryService
    return WorkspaceDeliveryService(WorkspaceSourcesDB(request.app.state.pg_pool))


async def get_workspace_kb_service(request: Request):
    """组装知识库目录输入服务，复用 KB 文档权限和对象读取能力。"""
    from knowledge_mining.mining.file_management.repositories_pg import PgStorageObjectRepository
    from knowledge_mining.mining.kb.db_workspace_sources import WorkspaceSourcesDB
    from knowledge_mining.mining.kb.services.document_service import DocumentService
    from knowledge_mining.mining.kb.services.workspace_kb_service import WorkspaceKbService

    config = request.app.state.object_store_config
    kb_db = KbDB(request.app.state.pg_pool)
    documents = DocumentService(
        kb_db,
        object_store=request.app.state.object_store,
        storage_objects=PgStorageObjectRepository(request.app.state.pg_pool),
        source_bucket=f"{config.bucket_prefix}source",
    )
    return WorkspaceKbService(
        WorkspaceSourcesDB(request.app.state.pg_pool), kb_db, documents,
    )


async def get_kb_service(request: Request) -> KbService:
    return KbService(KbDB(request.app.state.pg_pool))


async def get_document_service(request: Request) -> DocumentService:
    from knowledge_mining.mining.kb.services.document_service import DocumentService
    from knowledge_mining.mining.file_management.repositories_pg import (
        PgStorageObjectRepository,
    )

    config = request.app.state.object_store_config
    return DocumentService(
        KbDB(request.app.state.pg_pool),
        object_store=request.app.state.object_store,
        storage_objects=PgStorageObjectRepository(request.app.state.pg_pool),
        source_bucket=f"{config.bucket_prefix}source",
    )


async def get_folder_service(request: Request):
    from knowledge_mining.mining.kb.services.folder_service import FolderService
    return FolderService(KbDB(request.app.state.pg_pool))


async def get_user_service(request: Request) -> UserService:
    from knowledge_mining.mining.kb.services.user_service import UserService
    return UserService(KbDB(request.app.state.pg_pool))


def get_purge_service(request: Request) -> "Any":
    """统一硬删管线（2026-09-16 删除体系：pool + 对象存储注入）."""
    from knowledge_mining.mining.kb.services.purge_service import PurgeService
    return PurgeService(request.app.state.pg_pool,
                        getattr(request.app.state, "object_store", None))


async def get_artifact_db(request: Request) -> "Any":
    """61号：知识制品六表仓储。"""
    from knowledge_mining.mining.kb.db_artifacts import ArtifactDB
    return ArtifactDB(request.app.state.pg_pool)


async def get_artifact_service(request: Request) -> "Any":
    """61号：制品业务层（权限矩阵/生命周期/乐观锁）。"""
    from knowledge_mining.mining.kb.services.artifact_service import ArtifactService
    return ArtifactService(await get_artifact_db(request))


async def get_artifact_import_service(request: Request) -> "Any":
    """61号：Excel 三步导入向导（写路径经 ArtifactService 权限门禁）。"""
    from knowledge_mining.mining.kb.services.artifact_import_service import (
        ArtifactImportService,
    )
    return ArtifactImportService(await get_artifact_db(request))
