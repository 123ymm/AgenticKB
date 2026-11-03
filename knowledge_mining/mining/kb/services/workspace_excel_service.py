"""工作区 Excel 导入：持久化上传、统一预览、原子确认及来源生命周期。

文件先登记再上传到既有 source 桶的独立随机键；不会复用知识制品临时 token。
上传账拥有这些对象的生命周期，不与知识库内容寻址对象共享或交叉删除。
"""
from __future__ import annotations

import hashlib
import json
import logging
from uuid import uuid4

import anyio
from anyio import to_process

from knowledge_mining.mining.contracts.storage.types import ObjectLocation, PutOptions
from knowledge_mining.mining.contracts.storage.errors import StorageError, StorageObjectMissing
from knowledge_mining.mining.kb.services.workspace_service import (
    WorkspaceService, WorkspaceError, WorkspaceNotFound, WorkspaceArchived, WorkspaceInputError,
)
from knowledge_mining.mining.kb.services.workspace_excel_parser import (
    parse_excel, ExcelInputError, MAX_UPLOAD_BYTES, SAMPLE_ROWS,
)

logger = logging.getLogger(__name__)
from .workspace_source_access import assert_source_access, SourceUnavailable
_parser_limit = anyio.CapacityLimiter(2)


async def parse_bounded(content, file_name, sheet=None, header_row=1):
    """限制解析并发与执行时长；超时终止子进程，不留下后台解析线程。"""
    try:
        with anyio.fail_after(30):
            return await to_process.run_sync(
                parse_excel, content, file_name, sheet, header_row, cancellable=True, limiter=_parser_limit,
            )
    except ExcelInputError as exc:
        raise WorkspaceInputError(str(exc)) from None
    except TimeoutError:
        raise WorkspaceInputError("excel_parse_timeout") from None


def public_upload(row):
    return {k: row[k] for k in ("upload_id", "file_name", "sheets_json", "expires_at")}


def public_table(row):
    return {k: row[k] for k in ("table_id", "upload_id", "title", "sheet_name", "header_row",
                                "schema_json", "warnings_json", "row_count", "created_at",
                                "source_kind", "source_ref")}


class WorkspaceExcelService(WorkspaceService):
    def __init__(self, db, object_store, bucket, parser=parse_bounded):
        super().__init__(db)
        self._objects, self._bucket, self._parser = object_store, bucket, parser

    async def authorize(self, user, workspace_id, *, write=False):
        """上传读取请求体前先授权；真正落库时仍重新授权并锁行。"""
        async with self._db.transaction() as tx:
            return await self._access(tx, user, workspace_id, write=write)

    async def _access(self, tx, user, workspace_id, *, write=False):
        workspace = await self._workspace(tx, user, workspace_id, for_update=write)
        if write and workspace["status"] != "active":
            raise WorkspaceArchived()
        return workspace

    async def cleanup(self, user, workspace_id):
        """惰性回收过期且无活动表引用的对象，每次最多十个；失败保留账以便重试。

        锁住工作区，避免清理期间确认导入；归档不妨碍回收未使用的临时上传。
        """
        async with self._db.transaction() as tx:
            await self._workspace(tx, user, workspace_id, for_update=True)
            for row in await tx.expired_uploads(workspace_id):
                try:
                    location = self._location(row)
                    # 对上传成功但尚未写回版本号的记录，查当前版本再物理删除。
                    if not location.version_id:
                        stat = await self._objects.stat(location)
                        location = ObjectLocation(location.bucket, location.object_key, stat.version_id)
                    await self._objects.delete(location)
                except StorageObjectMissing:
                    pass
                except StorageError:
                    logger.warning("工作区上传对象回收失败：%s", row["upload_id"])
                    continue
                await tx.delete_upload(row["upload_id"])

    @staticmethod
    def _location(row):
        return ObjectLocation(row["bucket"], row["object_key"], row.get("object_version"))

    async def upload(self, user, workspace_id, file_name, content):
        await self.authorize(user, workspace_id, write=True)
        if len(content) > MAX_UPLOAD_BYTES:
            raise WorkspaceInputError("file_too_large")
        # 文件名只作显示与扩展名判断，绝不拼入对象路径。
        file_name = file_name.replace("\\", "/").rsplit("/", 1)[-1]
        catalog = await self._parser(content, file_name)
        await self.cleanup(user, workspace_id)
        upload_id = str(uuid4())
        record = dict(upload_id=upload_id, workspace_id=workspace_id, uploaded_by=user["id"],
                      file_name=file_name, bucket=self._bucket, object_key=f"workspace-inputs/v1/{upload_id}",
                      sha256=hashlib.sha256(content).hexdigest(), size_bytes=len(content), sheets=catalog["sheets"])
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id, write=True)
            if await tx.pending_count(workspace_id, user["id"]) >= 5:
                raise WorkspaceInputError("too_many_pending_uploads")
            await tx.create_upload(record)

        async def chunks():
            for start in range(0, len(content), 65536):
                yield content[start:start + 65536]

        # 登记先于外部写入：断电/取消仍有上传账，过期后能回收对象。
        try:
            with anyio.fail_after(60):
                result = await self._objects.put_stream(self._location(record), chunks(), PutOptions(
                    artifact_class="source", expected_sha256=record["sha256"], content_length=len(content),
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                         if file_name.lower().endswith(".xlsx") else "application/vnd.ms-excel",
                ))
        except TimeoutError:
            raise WorkspaceInputError("object_store_timeout") from None
        except StorageError:
            raise WorkspaceInputError("storage_unavailable") from None
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id, write=True)
            return public_upload(await tx.finish_upload(upload_id, result.version_id))

    async def uploads(self, user, workspace_id):
        await self.cleanup(user, workspace_id)
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id)
            return {"items": await tx.list_uploads(workspace_id)}

    async def _upload(self, tx, workspace_id, upload_id):
        row = await tx.get_upload(workspace_id, upload_id)
        if not row:
            raise WorkspaceNotFound()
        if not row["usable"] or row["state"] == "removed":
            raise WorkspaceInputError("upload_expired")
        if row["state"] != "ready":
            raise WorkspaceInputError("upload_not_ready")
        return row

    async def _parse_upload(self, user, workspace_id, upload_id, sheet, header_row):
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id)
            record = await self._upload(tx, workspace_id, upload_id)
        content = bytearray()
        try:
            with anyio.fail_after(60):
                async for chunk in self._objects.get_stream(self._location(record)):
                    if len(content) + len(chunk) > MAX_UPLOAD_BYTES:
                        raise WorkspaceInputError("file_too_large")
                    content.extend(chunk)
        except StorageObjectMissing:
            raise WorkspaceInputError("upload_object_missing") from None
        except StorageError:
            raise WorkspaceInputError("storage_unavailable") from None
        except TimeoutError:
            raise WorkspaceInputError("object_store_timeout") from None
        if hashlib.sha256(content).hexdigest() != record["sha256"]:
            raise WorkspaceInputError("upload_checksum_mismatch")
        parsed = await self._parser(bytes(content), record["file_name"], sheet, header_row)
        return parsed

    async def preview(self, user, workspace_id, upload_id, sheet, header_row):
        parsed = await self._parse_upload(user, workspace_id, upload_id, sheet, header_row)
        # 解析完成后再验权限，避免长解析期间归属权限已被撤销。
        await self.authorize(user, workspace_id)
        return {**parsed, "rows": parsed["rows"][:SAMPLE_ROWS]}

    @staticmethod
    def _retry(existing, request_hash):
        if existing["request_hash"] != request_hash:
            raise WorkspaceInputError("idempotency_conflict")
        if existing["deleted_at"] is not None:
            raise WorkspaceInputError("table_removed")
        return public_table(existing)

    async def confirm(self, user, workspace_id, upload_id, sheet, header_row, title, column_names, key):
        request_hash = hashlib.sha256(json.dumps(
            [upload_id, sheet, header_row, title, column_names], ensure_ascii=False, separators=(",", ":"),
        ).encode()).hexdigest()
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id, write=True)
            existing = await tx.find_request(workspace_id, key)
            if existing:
                return self._retry(existing, request_hash)
        parsed = await self._parse_upload(user, workspace_id, upload_id, sheet, header_row)
        if column_names is not None:
            names = [name.strip() for name in column_names]
            if len(names) != len(parsed["columns"]) or any(not name for name in names) or len(set(names)) != len(names):
                raise WorkspaceInputError("invalid_column_names")
            for col, name in zip(parsed["columns"], names):
                col["name"] = name
        record = dict(table_id=str(uuid4()), workspace_id=workspace_id, upload_id=upload_id, title=title,
                      sheet_name=sheet, header_row=header_row, columns=parsed["columns"], warnings=parsed["warnings"],
                      idempotency_key=key, request_hash=request_hash, created_by=user["id"])
        async with self._db.transaction() as tx:
            # 与归档、移除、其他确认操作共享工作区行锁；解析期间不占数据库锁。
            await self._access(tx, user, workspace_id, write=True)
            existing = await tx.find_request(workspace_id, key)
            if existing:
                return self._retry(existing, request_hash)
            await self._upload(tx, workspace_id, upload_id)
            return public_table(await tx.create_table(record, parsed["rows"]))

    async def process(self, user, workspace_id, table_id, operator, config, title, key, preview):
        """对完整输入执行算子；试跑只返回样例，确认后原子保存独立快照及加工配置。"""
        from .workspace_transform import transform
        if not title or len(title) > 100:
            raise WorkspaceInputError('结果名称不能为空且不能超过 100 字')
        request_hash = hashlib.sha256(json.dumps([table_id, operator, config, title], sort_keys=True).encode()).hexdigest()
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id, write=True)
            await assert_source_access(tx, user, workspace_id, table_id)
            if not preview:
                existing = await tx.find_request(workspace_id, key)
                if existing:
                    return self._retry(existing, request_hash)
            source = await tx.get_table(workspace_id, table_id)
            if not source:
                raise WorkspaceNotFound()
            rows = await tx.rows(table_id, 0, source['row_count'])
            try:
                if operator == 'manual':
                    from .workspace_manual import prepare_corrections
                    config = prepare_corrections(config, source['schema_json'], rows, table_id, user['id'])
                columns, result = transform(source['schema_json'], rows, operator, {**config, '_input_table_id': table_id})
            except (ValueError, TypeError) as exc:
                raise WorkspaceInputError(str(exc)) from None
            if preview:
                return dict(columns=columns, rows=result[:50], row_count=len(result), warnings=[])
            record = dict(table_id=str(uuid4()), workspace_id=workspace_id, upload_id=source['upload_id'],
                          source_kind=source['source_kind'], source_ref={**source['source_ref'],
                          'processing': {'parent_table_id': table_id, 'operator': operator, 'config': config}},
                          title=title, sheet_name='加工结果', header_row=1, columns=columns, warnings=[],
                          idempotency_key=key, request_hash=request_hash, created_by=user['id'])
            return public_table(await tx.create_table(record, result))

    async def rerun(self, user, workspace_id, table_id, key):
        """重跑所选结果的完整祖先链；所有新结果在同一事务提交，失败则全部回滚。"""
        from .workspace_transform import transform
        request_hash = hashlib.sha256(json.dumps(['rerun', table_id]).encode()).hexdigest()
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id, write=True)
            await assert_source_access(tx, user, workspace_id, table_id)
            existing = await tx.find_request(workspace_id, key)
            if existing:
                return self._retry(existing, request_hash)
            chain, seen = [], set()
            source = await tx.get_table(workspace_id, table_id)
            if not source:
                raise WorkspaceNotFound()
            while source['source_ref'].get('processing'):
                if source['table_id'] in seen or len(chain) >= 100:
                    raise WorkspaceInputError('加工链循环或超过 100 步')
                seen.add(source['table_id'])
                chain.append(source)
                source = await tx.get_table(workspace_id, source['source_ref']['processing']['parent_table_id'])
                if not source:
                    raise WorkspaceInputError('前序输入已移除，无法重跑')
            if not chain:
                raise WorkspaceInputError('请选择加工结果后重跑')
            rows = await tx.rows(source['table_id'], 0, source['row_count'])
            columns = source['schema_json']
            parent_id = source['table_id']
            for index, old in enumerate(reversed(chain)):
                step = old['source_ref']['processing']
                try:
                    if step['operator'] == 'manual' and any('base_table_id' not in c for c in step['config'].get('corrections', [])):
                        raise ValueError('旧版人工修正缺少记录身份，请核对后重新保存')
                    columns, rows = transform(columns, rows, step['operator'], {**step['config'], '_input_table_id': parent_id})
                except (ValueError, TypeError) as exc:
                    raise WorkspaceInputError(str(exc)) from None
                new_id = str(uuid4())
                last = index == len(chain) - 1
                record = dict(table_id=new_id, workspace_id=workspace_id, upload_id=source['upload_id'],
                              source_kind=source['source_kind'], source_ref={**source['source_ref'], 'processing': {
                                  **step, 'parent_table_id': parent_id, 'previous_table_id': old['table_id'], 'run_id': key}},
                              title=old['title'], sheet_name='加工结果', header_row=1, columns=columns, warnings=[],
                              idempotency_key=key if last else str(uuid4()), request_hash=request_hash,
                              created_by=user['id'])
                saved = await tx.create_table(record, rows)
                parent_id = new_id
            return public_table(saved)

    async def tables(self, user, workspace_id, offset=0, limit=50):
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id)
            result = await tx.list_tables(workspace_id, offset, limit)
            items, checked = [], set()
            for row in result['items']:
                try:
                    await assert_source_access(tx, user, workspace_id, row['table_id'], checked)
                    items.append({**public_table(row), 'file_name': row['file_name']})
                except SourceUnavailable:
                    items.append({**public_table(row), 'title': '来源不可访问', 'file_name': None,
                                  'source_ref': {}, 'schema_json': [], 'warnings_json': ['来源不存在或无权访问'],
                                  'row_count': 0, 'restricted': True})
            result['items'] = items
            return result

    async def table(self, user, workspace_id, table_id, *, offset=None, limit=50):
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id)
            row = await tx.get_table(workspace_id, table_id)
            if not row:
                raise WorkspaceNotFound()
            await assert_source_access(tx, user, workspace_id, table_id)
            if offset is not None:
                return {"items": await tx.rows(table_id, offset, limit), "total": row["row_count"]}
            return {**public_table(row), "file_name": row["file_name"]}

    async def remove(self, user, workspace_id, table_id):
        async with self._db.transaction() as tx:
            await self._access(tx, user, workspace_id, write=True)
            if not await tx.get_table(workspace_id, table_id):
                raise WorkspaceNotFound()
            if await tx.has_processing_children(workspace_id, table_id):
                raise WorkspaceInputError('此表已有加工结果，请先移除下游结果')
            await tx.remove_table(workspace_id, table_id)
        # 上传满一小时且无其他活动表引用后，才回收原文件。
        await self.cleanup(user, workspace_id)
