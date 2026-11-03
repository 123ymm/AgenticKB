"""工作区知识库目录来源：把用户可见文件固化为独立输入表。"""
from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from knowledge_mining.mining.kb.db import KbDB
from knowledge_mining.mining.kb.services.document_service import DocumentService
from knowledge_mining.mining.kb.services.workspace_excel_service import (
    WorkspaceInputError,
    public_table,
)
from knowledge_mining.mining.kb.services.workspace_service import WorkspaceService
from .workspace_source_access import assert_source_access


KB_COLUMNS = [
    {"column_id": "c1", "name": "知识库", "type": "text"},
    {"column_id": "c2", "name": "目录", "type": "text"},
    {"column_id": "c3", "name": "文件", "type": "text"},
    {"column_id": "c4", "name": "文件ID", "type": "text"},
    {"column_id": "c5", "name": "文件类型", "type": "text"},
    {"column_id": "c6", "name": "状态", "type": "text"},
    {"column_id": "c7", "name": "修改时间", "type": "text"},
    {"column_id": "c8", "name": "正文", "type": "text"},
]


class WorkspaceKbService(WorkspaceService):
    """编排工作区权限、KB 可见性、文档读取和输入表落库。"""

    def __init__(self, db, kb_db: KbDB, documents: DocumentService):
        super().__init__(db)
        self._kb_db = kb_db
        self._documents = documents

    async def visible_kbs(self, user, workspace_id):
        async with self._db.transaction() as tx:
            workspace = await self._workspace(tx, user, workspace_id)
        return await self._kb_db.list_visible(user_id=user["id"], domain=workspace["domain_id"])

    async def folders(self, user, workspace_id, kb_id):
        await self._assert_kb_in_workspace(user, workspace_id, kb_id)
        return await self._kb_db.list_folders(kb_id)

    async def documents(self, user, workspace_id, kb_id, folder_id=None):
        await self._assert_kb_in_workspace(user, workspace_id, kb_id)
        directory_prefix = None
        if folder_id:
            folder = await self._kb_db.get_folder(folder_id)
            if not folder or folder["kb_id"] != kb_id:
                raise WorkspaceInputError("kb_folder_not_found")
            # 选择一个目录时包含其子目录，和知识库文件管理器的目录树语义一致。
            directory_prefix = folder["path"]
        return await self._kb_db.list_documents_in_kb(
            kb_id=kb_id, directory_prefix=directory_prefix, limit=500, offset=0,
        )

    async def preview(self, user, workspace_id, kb_id, document_ids):
        _, rows = await self._build_rows(user, workspace_id, kb_id, document_ids)
        return {"columns": KB_COLUMNS, "rows": rows[:50], "row_count": len(rows), "warnings": []}

    async def confirm(self, user, workspace_id, kb_id, folder_id, document_ids, title, key):
        request_hash = hashlib.sha256(json.dumps(
            [kb_id, folder_id, sorted(document_ids), title],
            ensure_ascii=False, separators=(",", ":"),
        ).encode()).hexdigest()
        async with self._db.transaction() as tx:
            await self._access_workspace(tx, user, workspace_id, write=True)
            existing = await tx.find_request(workspace_id, key)
            if existing:
                await assert_source_access(tx, user, workspace_id, existing['table_id'])
                if existing["request_hash"] != request_hash:
                    raise WorkspaceInputError("idempotency_conflict")
                if existing["deleted_at"] is not None:
                    raise WorkspaceInputError("table_removed")
                return public_table(existing)

        source_ref, rows = await self._build_rows(user, workspace_id, kb_id, document_ids)
        record = dict(
            table_id=str(uuid4()), workspace_id=workspace_id, upload_id=None,
            source_kind="kb", source_ref={**source_ref, "folder_id": folder_id},
            title=title, sheet_name="知识库目录", header_row=1, columns=KB_COLUMNS,
            warnings=[], idempotency_key=key, request_hash=request_hash,
            created_by=user["id"],
        )
        async with self._db.transaction() as tx:
            await self._access_workspace(tx, user, workspace_id, write=True)
            existing = await tx.find_request(workspace_id, key)
            if existing:
                await assert_source_access(tx, user, workspace_id, existing['table_id'])
                if existing["request_hash"] != request_hash:
                    raise WorkspaceInputError("idempotency_conflict")
                return public_table(existing)
            return public_table(await tx.create_table(record, rows))

    async def _access_workspace(self, tx, user, workspace_id, *, write=False):
        workspace = await self._workspace(tx, user, workspace_id, for_update=write)
        if write and workspace["status"] != "active":
            from knowledge_mining.mining.kb.services.workspace_service import WorkspaceArchived
            raise WorkspaceArchived()
        return workspace

    async def _assert_kb_in_workspace(self, user, workspace_id, kb_id):
        async with self._db.transaction() as tx:
            workspace = await self._access_workspace(tx, user, workspace_id)
        kb = await self._kb_db.get_kb(kb_id)
        if not kb or kb.get("domain") != workspace["domain_id"]:
            raise WorkspaceInputError("kb_not_visible")
        if not await self._kb_db.is_visible(kb_id=kb_id, user_id=user["id"]):
            raise WorkspaceInputError("kb_not_visible")
        return kb

    async def _build_rows(self, user, workspace_id, kb_id, document_ids):
        if not document_ids or len(document_ids) > 500:
            raise WorkspaceInputError("invalid_document_selection")
        kb = await self._assert_kb_in_workspace(user, workspace_id, kb_id)
        seen = set()
        selected_ids = []
        rows = []
        for ordinal, document_id in enumerate(document_ids, 1):
            if document_id in seen:
                continue
            seen.add(document_id)
            selected_ids.append(document_id)
            doc = await self._kb_db.get_document_identity(document_id)
            if not doc or doc.get("kb_id") != kb_id:
                raise WorkspaceInputError("kb_document_not_found")
            content = ""
            try:
                payload = await self._documents.read_object_bytes(
                    document_id=document_id, user_id=user["id"], max_bytes=256 * 1024,
                )
                if payload is not None:
                    content = payload.decode("utf-8", errors="replace")
            except Exception:  # 内容不可读时保留文档元数据，不阻断整批目录接入。
                content = json.dumps({"unavailable": True}, ensure_ascii=False)
            modified = doc.get("modified_at") or doc.get("created_at") or ""
            if hasattr(modified, "isoformat"):
                modified = modified.isoformat()
            rows.append({"source_row": ordinal, "data": {
                "c1": kb["name"], "c2": doc.get("directory_path") or "根目录",
                "c3": doc["document_name"], "c4": str(doc["id"]),
                "c5": doc.get("document_type") or "未知", "c6": doc.get("status") or "unknown",
                "c7": str(modified), "c8": content,
            }})
        return {
            "kb_id": kb_id, "kb_name": kb["name"], "document_ids": selected_ids,
            "source_label": f"{kb['name']} / 知识库目录",
        }, rows
