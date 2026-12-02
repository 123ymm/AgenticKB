"""Document (asset_documents identity) management.

KB 独占 asset_documents 写（身份 + 文件位置）。mining 读文档产 snapshot+知识（P4）。
状态读时派生（KbDB.derive_document_status），不存 status 列。
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import hashlib
import shutil
import tempfile
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from psycopg.errors import UniqueViolation

from knowledge_mining.mining.infra.archive_extractor import extract_archive, extract_zip
from knowledge_mining.mining.ingestion.preprocessing import extract_chm
from knowledge_mining.mining.infra.upload_config import UploadConfig
from knowledge_mining.mining.contracts.file_management import (
    StorageObjectRecord,
    StorageObjectRepository,
)
from knowledge_mining.mining.contracts.storage.port import ObjectStorePort
from knowledge_mining.mining.contracts.storage.types import ObjectLocation, PutOptions
from knowledge_mining.mining.infra.object_store.keys import build_object_key
from knowledge_mining.mining.kb.db import KbDB
from knowledge_mining.mining.kb.services.folder_service import FolderService
from knowledge_mining.mining.kb.services.kb_service import (
    DOC_404, DOC_READ_403, KB_404, Duplicate, Forbidden, KbService, NotFound,
)
from knowledge_mining.mining.kb.storage import build_document_key, build_storage_path


def _stat_meta(path: Path) -> tuple[int, str]:
    """返回 (字节数, ISO 修改时间)。文件管理器列表展示用。"""
    try:
        st = path.stat()
        return st.st_size, datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
    except OSError:
        return 0, _utcnow_iso()


#: 扩展名 → MIME 回落表。浏览器对 .md 常给 application/octet-stream（或空），
#: 盲信 multipart content_type 会把 mime 记错导致解析链拒收（BUG-2，批次1）。
_EXTENSION_MIME: dict[str, str] = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".html": "text/html",
    ".htm": "text/html",
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".csv": "text/csv",
    ".json": "application/json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".zip": "application/zip",
    ".chm": "application/vnd.ms-htmlhelp",
    ".hdx": "application/zip",
}

_GENERIC_MIME = {"", "application/octet-stream"}


def resolve_upload_mime(filename: str, declared: str | None) -> str:
    """已知扩展名以扩展名映射为准；未知扩展名回落声明 MIME。

    2026-11-25（S2）策略收紧：原"具体声明优先"会让客户端（浏览器/
    HTTP 库）注册表级的错标直通入库——典型如 Windows 把 .csv 报成
    ``application/vnd.ms-excel``（Firefox 同病），csv 文件会进旧二进制
    转换链必失败。服务端扩展名映射是上传边界的权威事实源；声明 MIME
    只用于映射表未覆盖的扩展名（保留对未知格式的宽容）。泛型声明
    （空/octet-stream）同样回落。
    """
    declared = (declared or "").strip().lower()
    mapped = _EXTENSION_MIME.get(Path(filename).suffix.lower())
    if mapped is not None:
        return mapped
    if declared not in _GENERIC_MIME:
        return declared
    return "application/octet-stream"


#: 上传扩展名白名单（BUG-02）：从 MIME 回落表派生，两者永不脱节
#: （.chm/.hdx 是正式支持的归档格式，见 UploadConfig.archive_exts_set）。
_ALLOWED_EXTS = frozenset(_EXTENSION_MIME)

#: 归档成员的资产格式豁免集（BUG-02 口径 2026-11-26）：真实 hdx/chm 包
#: 天然内嵌图片与 CHM 索引部件——批次2b 决策"全部入库，含图片等资产"
#: 继续成立。成员白名单 = 文档格式 ∪ 资产格式；可执行/任意二进制整包拒。
_ARCHIVE_ASSET_EXTS = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".bmp", ".webp", ".ico",
    ".hhc", ".hhk", ".hhp", ".css",
})


def _validate_extension(filename: str) -> None:
    """上传入口前置白名单（BUG-02）：扩展名不在支持集合 → ValueError
    （上传/替换/MCP 三条路由均映射 400）。此前未知扩展名回落
    octet-stream 照常入库，只能等挖掘层失败兜底。"""
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_EXTS:
        raise ValueError(
            f"不支持的文件类型 {ext or '(无扩展名)'}；"
            f"支持：{'、'.join(sorted(e[1:] for e in _ALLOWED_EXTS))}"
        )


def _reject_disallowed_members(extracted_files: list[str]) -> None:
    """归档成员整包预检（BUG-02）：任一成员既非文档格式也非资产格式 →
    整包 ValueError。须在建目录/入库之前调用，拒绝时不留任何残留；
    越界成员在错误中列出（前 10 个 + 总数）。"""
    member_ok = _ALLOWED_EXTS | _ARCHIVE_ASSET_EXTS
    bad = [rel for rel in extracted_files
           if Path(rel).suffix.lower() not in member_ok]
    if bad:
        shown = "、".join(bad[:10])
        if len(bad) > 10:
            shown += f" 等 {len(bad)} 个文件"
        raise ValueError(
            f"归档包含不支持的文件类型：{shown}；"
            f"支持：{'、'.join(sorted(e[1:] for e in member_ok))}"
        )


#: 同步解压的成员数阈值（批次2c）：≤ 此值的归档在 HTTP 请求内同步完成，
#: 超出走后台任务（网关 proxy_read_timeout 300s 内 200 成员有余量）。
SYNC_ARCHIVE_MEMBERS = 200

#: chm 无廉价成员枚举——按包体大小决策同步/异步（超过即异步）
_ASYNC_ARCHIVE_BYTES = 10 * 1024 * 1024

#: 后台归档任务的强引用（防事件循环只留弱引用被 GC）
_archive_bg_tasks: set = set()


def is_upload_archive(filename: str) -> bool:
    """按扩展名判定归档上传（统一入口 intake_upload 的分流依据）。"""
    return Path(filename).suffix.lower() in UploadConfig().archive_exts_set


async def _run_archive_task(
    task_id: str, svc: "DocumentService", *,
    kb_id: str, owner_id: str, archive_path: Path,
    archive_name: str, max_member_bytes: int | None,
    on_complete: Any = None, base_directory: str | None = None,
) -> None:
    """后台解压任务：进度回写注册表，结束删暂存包。

    57号P1-2：解压**成功后**才触发 on_complete（调用方的自动挖掘入队）——
    202 响应时文档集尚未成形，提前入队会 kb_empty 或只挖到部分成员。
    58号§2.5：base_directory 透传（大包异步路径与同步路径同落位规则）。
    """
    from knowledge_mining.mining.kb.services.archive_tasks import registry

    try:
        docs = await svc.upload_archive_path(
            kb_id=kb_id, owner_id=owner_id, archive_path=archive_path,
            archive_name=archive_name, persist_archive=True,
            max_member_bytes=max_member_bytes, base_directory=base_directory,
            on_progress=lambda done, total, name: registry.update(
                task_id, done=done, total=total),
        )
        # codex P2-6（58号二审）：先跑 on_complete（自动挖掘入队+note_mining 写回）
        # 再置 completed——前端见 completed 即停轮询，先 complete 后回调会把
        # auto_mine 结果写在无人再看的位置。回调自身 try/except 兜底，
        # 入队失败不阻断任务终态化。
        if on_complete is not None:
            try:
                outcome = on_complete(registry.get(task_id) or {})
                if inspect.isawaitable(outcome):
                    await outcome
            except Exception:
                logging.getLogger(__name__).exception(
                    "archive on_complete callback failed (task=%s)", task_id)
        registry.complete(task_id, document_count=len(docs), failed=0)
    except Exception as exc:
        registry.fail(task_id, f"{type(exc).__name__}: {exc}")
    finally:
        try:
            archive_path.unlink(missing_ok=True)
        except OSError:
            pass


async def count_archive_members(archive_path: Path) -> int:
    """不解压的前提下数归档成员数（zip/hdx 读中央目录；chm 无廉价枚举，
    调用方应按包大小决策或直接走异步）。"""
    import zipfile
    ext = archive_path.suffix.lower()
    if ext in {".zip", ".hdx"}:
        with zipfile.ZipFile(archive_path, "r") as zf:
            return sum(1 for i in zf.infolist() if not i.is_dir())
    raise ValueError(f"cannot count members of {ext} without extraction")


class UploadTooLarge(Exception):
    """上传超过大小上限（路由映射 413）。"""

    def __init__(self, message: str, *, limit_bytes: int):
        super().__init__(message)
        self.limit_bytes = limit_bytes


class ContentRevisionConflict(Exception):
    """The file changed or was removed while its replacement was uploaded."""


_SPILL_CHUNK = 256 * 1024

# 57号D5 开箱检查：文件头魔数 → 扩展名（只校验有可靠魔数的格式；
# md/txt/html/json/chm/hdx 等无廉价可靠签名，维持挖掘层失败兜底）。
_MAGIC_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".zip": (b"PK\x03\x04", b"PK\x05\x06"),
    ".docx": (b"PK\x03\x04", b"PK\x05\x06"),
    ".xlsx": (b"PK\x03\x04", b"PK\x05\x06"),
    ".pptx": (b"PK\x03\x04", b"PK\x05\x06"),
}
_MAGIC_HEAD_BYTES = 8


def _validate_magic_bytes(staging: Path, suffix: str) -> None:
    """替换路径的廉价开箱检查：文件头与扩展名不符 → ValueError（HTTP 400）。

    空 zip（PK\\x05\\x06 结尾目录）合法；非 zip 容器的 office 老格式（.doc/.xls）
    与文本类不在此列——同名规则交给同扩展名校验。
    OOXML（docx/xlsx/pptx）额外验包结构（codex P2：仅 PK 头挡不住任意 zip
    冒充）——[Content_Types].xml + 对应入口目录必须在包内。
    """
    suffix = suffix.lower()
    expected = _MAGIC_SIGNATURES.get(suffix)
    if not expected:
        return
    with staging.open("rb") as fh:
        head = fh.read(_MAGIC_HEAD_BYTES)
    if not any(head.startswith(sig) for sig in expected):
        raise ValueError(
            f"文件内容与扩展名不符（{suffix} 的文件头不对）：请确认上传的是真实的"
            f"{suffix[1:].upper()} 文件，或改用正确的扩展名作为新文件上传。"
        )
    ooxml_entry = {".docx": "word/", ".xlsx": "xl/", ".pptx": "ppt/"}.get(suffix)
    if ooxml_entry:
        import zipfile
        try:
            with zipfile.ZipFile(staging) as zf:
                names = zf.namelist()
        except Exception:
            raise ValueError(
                f"文件内容与扩展名不符（{suffix} 不是有效的 zip 包）：请确认上传的"
                f"是真实的 {suffix[1:].upper()} 文件。"
            ) from None
        if ("[Content_Types].xml" not in names
                or not any(n.startswith(ooxml_entry) for n in names)):
            raise ValueError(
                f"文件内容与扩展名不符（{suffix} 包内缺少 [Content_Types].xml 或 "
                f"{ooxml_entry} 结构）：请确认是真实的 {suffix[1:].upper()} 文件。"
            )


def _file_chunks(path: Path) -> AsyncIterator[bytes]:
    """从磁盘文件分块读出（异步生成器）。"""
    async def _gen() -> AsyncIterator[bytes]:
        with path.open("rb") as fh:
            while True:
                block = fh.read(_SPILL_CHUNK)
                if not block:
                    break
                yield block
    return _gen()


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_directory(directory_path: str | None) -> str:
    """Normalize a user directory path after the traversal guard has run."""
    return "/".join(
        part for part in (directory_path or "").split("/") if part not in ("", ".")
    )


async def _bytes_stream(content: bytes) -> AsyncIterator[bytes]:
    yield content


class DocumentService:
    def __init__(
        self,
        db: KbDB,
        upload_root: Path | None = None,
        *,
        object_store: ObjectStorePort | None = None,
        storage_objects: StorageObjectRepository | None = None,
        source_bucket: str | None = None,
    ) -> None:
        self._db = db
        self._svc = KbService(db)
        # 实例化时读 UploadConfig（OS env UPLOAD_ROOT 覆盖 .env）——测试可指向 tmp
        self._upload_root = Path(upload_root) if upload_root else UploadConfig().upload_root_path
        self._folders = FolderService(db, self._upload_root)
        self._object_store = object_store
        self._storage_objects = storage_objects
        self._source_bucket = source_bucket

    # ----------------------------------------------------- upload

    async def upload(
        self, *, kb_id: str, owner_id: str, filename: str, content: bytes,
        directory_path: str | None = None, document_type: str | None = None,
        mime: str | None = None,
    ) -> dict[str, Any]:
        kb = await self._db.get_kb(kb_id)
        if kb is None:
            raise NotFound(KB_404)
        await self._svc._assert_write(kb_id, owner_id)  # IDOR 防护：写权限校验（admin/owner/editor）
        # Preserve the existing traversal validation without writing bytes to
        # the legacy upload root.  Object keys are content-addressed and never
        # derive from user-provided names or directory paths.
        build_storage_path(self._upload_root, kb_id, directory_path, filename)
        normalized_directory = _normalize_directory(directory_path)
        normalized_filename = Path(filename).name
        storage_object = await self._store_source(
            content=content, mime=resolve_upload_mime(filename, mime),
        )
        return await self._register_uploaded_document(
            kb=kb, kb_id=kb_id, owner_id=owner_id,
            normalized_directory=normalized_directory, normalized_filename=normalized_filename,
            storage_object=storage_object, document_type=document_type,
        )

    async def upload_stream(
        self, *, kb_id: str, owner_id: str, filename: str,
        stream: AsyncIterator[bytes],
        mime: str | None = None, directory_path: str | None = None,
        document_type: str | None = None, max_bytes: int | None = None,
    ) -> dict[str, Any]:
        """流式上传（P01-S1）：路由分块喂入，进程内存与文件大小无关。

        ``max_bytes`` 上限在落盘暂存阶段强制（超限 UploadTooLarge → 路由 413），
        不会触碰对象存储或文档表。
        """
        kb = await self._db.get_kb(kb_id)
        if kb is None:
            raise NotFound(KB_404)
        await self._svc._assert_write(kb_id, owner_id)
        build_storage_path(self._upload_root, kb_id, directory_path, filename)
        normalized_directory = _normalize_directory(directory_path)
        normalized_filename = Path(filename).name
        storage_object = await self._store_source_stream(
            stream, mime=resolve_upload_mime(filename, mime), max_bytes=max_bytes,
        )
        return await self._register_uploaded_document(
            kb=kb, kb_id=kb_id, owner_id=owner_id,
            normalized_directory=normalized_directory,
            normalized_filename=normalized_filename,
            storage_object=storage_object, document_type=document_type,
        )

    async def intake_upload(
        self, *, kb_id: str, owner_id: str, filename: str,
        stream: AsyncIterator[bytes],
        directory_path: str | None = None,
        document_type: str | None = None,
        mime: str | None = None,
        file_max_bytes: int | None = None,
        on_archive_complete: Any = None,
    ) -> dict[str, Any]:
        """统一上传入口（同源收敛）：普通文件直传 / 归档解压，一个方法两个入口。

        网页路由（/documents POST）与 MCP 直传（upload-direct）都走这里，
        差异只剩各自的 HTTP 响应映射与大小上限（file_max_bytes）。

        返回形状（kind 供调用方分支，不外泄）：
        - ``{"kind": "file", "document": {...}}``           单文件（upload_stream 结果）
        - ``{"kind": "archive", "documents": [...]}``        归档同步解压完成
        - ``{"kind": "archive_task", "archive_task_id", "status": "processing"}``
          大归档后台解压中（调用方提示轮询/稍后查看）

        58号§2.5：directory_path 同样作用于归档——落位
        ``{directory_path}/{压缩包名}/…``（根目录 = ``{压缩包名}/…``）。此前
        归档分支不透传 directory（网页在子文件夹传 ZIP 落到库根目录的现存
        bug，本方法即为修复点：服务层修一遍，网页+MCP 同时受益）。
        """
        # BUG-02：上传入口前置白名单——网页与 MCP 同源收敛于此，未过审的
        # 扩展名在触碰任何存储/DB 之前拒绝（路由映射 400）。
        _validate_extension(filename)
        cfg = UploadConfig()
        # 归一一次，两个分支共用同一目录口径（upload_stream 内还会再归一，幂等）
        normalized_directory = _normalize_directory(directory_path)
        if not is_upload_archive(filename):
            document = await self.upload_stream(
                kb_id=kb_id, owner_id=owner_id, filename=filename,
                stream=stream, directory_path=normalized_directory,
                document_type=document_type, mime=mime,
                max_bytes=(
                    file_max_bytes
                    if file_max_bytes is not None else cfg.upload_max_file_size
                ),
            )
            return {"kind": "file", "document": document}

        # 归档需完整字节——分块落临时文件（内存有界），包体上限强制。
        with TemporaryDirectory(prefix="agentickb-archive-") as tmp:
            archive_path = Path(tmp) / Path(filename).name
            written = 0
            with archive_path.open("wb") as fh:
                async for chunk in stream:
                    written += len(chunk)
                    if written > cfg.upload_max_archive_size:
                        raise UploadTooLarge(
                            (f"归档上传 {written} 字节超过上限 "
                             f"{cfg.upload_max_archive_size} 字节"),
                            limit_bytes=cfg.upload_max_archive_size,
                        )
                    fh.write(chunk)

            # 同步阈值：zip/hdx 按成员数；chm 按包体大小（无廉价成员枚举）
            ext = archive_path.suffix.lower()
            if ext == ".chm":
                go_async = archive_path.stat().st_size > _ASYNC_ARCHIVE_BYTES
            else:
                try:
                    member_count = await count_archive_members(archive_path)
                except Exception:
                    member_count = SYNC_ARCHIVE_MEMBERS + 1  # 数不清→异步兜底
                go_async = member_count > SYNC_ARCHIVE_MEMBERS

            if not go_async:
                docs = await self.upload_archive_path(
                    kb_id=kb_id, owner_id=owner_id, archive_path=archive_path,
                    archive_name=filename, persist_archive=True,
                    base_directory=normalized_directory,
                )
                return {"kind": "archive", "documents": docs}

            # 大包异步（批次2c）：包转存进程级暂存（请求临时目录随请求结束
            # 清理），后台解压，返回任务 ID 供轮询。
            from knowledge_mining.mining.kb.services.archive_tasks import registry

            task_id = registry.create(
                kb_id=kb_id, archive_name=filename,
                directory=normalized_directory,
            )
            staging_dir = Path(tempfile.gettempdir()) / "agentickb-archive-tasks"
            staging_dir.mkdir(parents=True, exist_ok=True)
            staging_path = staging_dir / f"{task_id}{archive_path.suffix}"
            shutil.copyfile(archive_path, staging_path)
            task = asyncio.create_task(_run_archive_task(
                task_id, self, kb_id=kb_id, owner_id=owner_id,
                archive_path=staging_path, archive_name=filename,
                max_member_bytes=cfg.upload_max_file_size,
                on_complete=on_archive_complete, base_directory=normalized_directory,
            ))
            _archive_bg_tasks.add(task)
            task.add_done_callback(_archive_bg_tasks.discard)
            return {
                "kind": "archive_task", "archive_task_id": task_id,
                "status": "processing",
            }

    async def _register_uploaded_document(
        self, *, kb: dict[str, Any], kb_id: str, owner_id: str,
        normalized_directory: str, normalized_filename: str,
        storage_object: StorageObjectRecord, document_type: str | None,
    ) -> dict[str, Any]:
        """内容入库后的文档登记（含软删同名复活，P08-S1）。单文件/zip 共用。"""
        document_key = build_document_key(normalized_directory, normalized_filename)
        soft_deleted = await self._db.find_document_by_location(
            kb_id, normalized_directory, normalized_filename, include_deleted=True,
        )
        if soft_deleted is not None and soft_deleted.get("deleted_at") is None:
            raise Duplicate(
                f"同目录已存在同名文件「{normalized_filename}」；"
                "更新内容请使用「替换当前文件」。")
        if soft_deleted is not None and soft_deleted.get("deleted_at") is not None:
            revived = await self._db.revive_document_from_storage(
                soft_deleted["id"],
                storage_object_id=storage_object.id,
                source_raw_hash=storage_object.sha256,
                file_size=storage_object.size, modified_at=_utcnow_iso(),
                expected_kb_id=kb_id, expected_directory_path=normalized_directory,
                expected_document_name=normalized_filename,
            )
            if revived is not None:
                revived["status"] = "uploaded"
                return revived
            raise Duplicate("目标文件的位置或状态已改变，请刷新后重新上传。")
        # A moved document retains its key. Reusing its old display location
        # must create a distinct identity, not collide with that retained key.
        if await self._db.find_document_by_key(kb_id, document_key, include_deleted=True):
            document_key = f"doc:/{uuid.uuid4().hex}/{normalized_filename}"
        doc = await self._db.insert_document_from_storage(
            domain=kb["domain"], kb_id=kb_id,
            document_key=document_key,
            document_name=normalized_filename,
            storage_object_id=storage_object.id,
            source_raw_hash=storage_object.sha256,
            directory_path=normalized_directory, document_type=document_type,
            owner_id=owner_id, file_size=storage_object.size, modified_at=_utcnow_iso(),
        )
        doc["status"] = "uploaded"
        return doc

    async def _store_source_stream(
        self, stream: AsyncIterator[bytes], *, mime: str | None,
        max_bytes: int | None = None,
        expect_suffix: str | None = None,
    ) -> StorageObjectRecord:
        """流式落 source 对象：分块暂存 + 增量 sha256 → 去重检查 → 流式上传。

        内容寻址要求先有哈希才知道 object_key——单遍暂存（磁盘）+ 第二遍
        从暂存文件流式 put_stream，全程不在内存持有整包。
        expect_suffix（57号D5 开箱检查）：非 None 时校验暂存文件头与扩展名
        匹配（PDF/zip 容器族），挡"改了扩展名的假文件"——只挂替换路径。
        """
        if self._object_store is None or self._storage_objects is None or not self._source_bucket:
            raise RuntimeError("KB object storage is not configured")
        sha = hashlib.sha256()
        size = 0
        with TemporaryDirectory(prefix="agentickb-upload-") as tmp:
            staging = Path(tmp) / "staged.bin"
            with staging.open("wb") as fh:
                async for chunk in stream:
                    if not chunk:
                        continue
                    size += len(chunk)
                    if max_bytes is not None and size > max_bytes:
                        raise UploadTooLarge(
                            f"upload exceeds limit: {size} > {max_bytes} bytes",
                            limit_bytes=max_bytes,
                        )
                    fh.write(chunk)
                    sha.update(chunk)
            if expect_suffix:
                _validate_magic_bytes(staging, expect_suffix)
            digest = sha.hexdigest()
            object_key = build_object_key("source", digest)
            existing = await self._storage_objects.find_by_location(
                self._source_bucket, object_key, None,
            )
            if existing is not None:
                if (existing.sha256 != digest or existing.size != size
                        or existing.state != "AVAILABLE"):
                    raise ValueError("registered storage object does not match upload content")
                return existing
            put_result = await self._object_store.put_stream(
                ObjectLocation(bucket=self._source_bucket, object_key=object_key),
                _file_chunks(staging),
                PutOptions(
                    artifact_class="source", mime=mime, expected_sha256=digest,
                    content_length=size,
                ),
            )
            if put_result.sha256 != digest or put_result.size != size:
                raise ValueError("object storage verification failed")
        return await self._register_source_object(
            object_key=object_key, sha256=digest, size=size,
            mime=mime, etag=put_result.etag,
        )

    async def read_object_bytes(
        self, *, document_id: str, user_id: str, max_bytes: int = 20 * 1024 * 1024,
    ) -> bytes | None:
        """有界读取对象字节（onenet 预览渲染用；legacy 本地文档返回 None）."""
        doc = await self._db.get_document_identity(document_id)
        if doc is None:
            raise NotFound(DOC_404)
        await self._assert_document_read(doc, user_id)
        if not doc.get("storage_object_id"):
            return None
        if self._object_store is None or self._storage_objects is None:
            raise RuntimeError("KB object storage is not configured")
        record = await self._storage_objects.get(doc["storage_object_id"])
        if record is None or record.state != "AVAILABLE":
            raise NotFound(DOC_404)
        from knowledge_mining.mining.contracts.storage.types import ObjectLocation

        stream = self._object_store.get_stream(ObjectLocation(
            bucket=record.bucket, object_key=record.object_key,
            version_id=record.object_version_id,
        ))
        buf = bytearray()
        async for chunk in stream:
            buf.extend(chunk)
            if len(buf) > max_bytes:
                raise UploadTooLarge(
                    f"object exceeds preview bound {max_bytes}",
                    limit_bytes=max_bytes)
        return bytes(buf)

    async def store_source_bytes(
        self, payload: bytes, *, mime: str,
    ) -> StorageObjectRecord:
        """整包字节 → source 对象（内容寻址 + 登记）。

        onenet 导入等「服务端生成的字节」走这里（47 号）：复用流式路径的
        哈希/去重/登记语义，不经过 HTTP 上传链路。
        """
        async def _stream() -> AsyncIterator[bytes]:
            yield payload

        return await self._store_source_stream(_stream(), mime=mime)

    async def _register_source_object(
        self, *, object_key: str, sha256: str, size: int,
        mime: str | None, etag: str,
    ) -> StorageObjectRecord:
        registered = await self._storage_objects.register(
            StorageObjectRecord(
                id=f"obj_{uuid.uuid4().hex}",
                provider=getattr(self._object_store, "provider", "unknown"),
                bucket=self._source_bucket, object_key=object_key,
                object_version_id=None, sha256=sha256,
                size=size, mime=mime, etag=etag,
                artifact_class="source", state="AVAILABLE", created_at=_utcnow_iso(),
                last_verified_at=_utcnow_iso(),
            )
        )
        if (registered.sha256 != sha256 or registered.size != size
                or registered.state != "AVAILABLE"):
            raise ValueError("registered storage object does not match upload content")
        return registered

    async def _store_source(
        self, *, content: bytes, mime: str | None,
    ) -> StorageObjectRecord:
        """Put bytes at their immutable content-addressed location and register them.

        The object record is only created after ``put_stream`` has verified the
        expected checksum.  A duplicate upload reuses the existing registry
        record, so no document can point at an unregistered local file.
        """
        if self._object_store is None or self._storage_objects is None or not self._source_bucket:
            raise RuntimeError("KB object storage is not configured")
        sha256 = hashlib.sha256(content).hexdigest()
        object_key = build_object_key("source", sha256)
        existing = await self._storage_objects.find_by_location(
            self._source_bucket, object_key, None,
        )
        if existing is not None:
            if (
                existing.sha256 != sha256
                or existing.size != len(content)
                or existing.state != "AVAILABLE"
            ):
                raise ValueError("registered storage object does not match upload content")
            return existing
        put_result = await self._object_store.put_stream(
            ObjectLocation(bucket=self._source_bucket, object_key=object_key),
            _bytes_stream(content),
            PutOptions(
                artifact_class="source", mime=mime, expected_sha256=sha256,
                content_length=len(content),
            ),
        )
        if put_result.sha256 != sha256 or put_result.size != len(content):
            raise ValueError("object storage verification failed")
        registered = await self._storage_objects.register(
            StorageObjectRecord(
                id=f"obj_{uuid.uuid4().hex}",
                provider=getattr(self._object_store, "provider", "unknown"),
                bucket=self._source_bucket, object_key=object_key,
                # The content-addressed source location is the immutable
                # identity; do not make dedup depend on optional S3 versioning.
                object_version_id=None, sha256=sha256,
                size=put_result.size, mime=mime, etag=put_result.etag,
                artifact_class="source", state="AVAILABLE", created_at=_utcnow_iso(),
                last_verified_at=_utcnow_iso(),
            )
        )
        if (
            registered.sha256 != sha256
            or registered.size != len(content)
            or registered.state != "AVAILABLE"
        ):
            raise ValueError("registered storage object does not match upload content")
        return registered

    async def upload_zip(
        self, *, kb_id: str, owner_id: str, zip_bytes: bytes, filename: str = "upload.zip",
    ) -> list[dict[str, Any]]:
        """旧签名（整包 bytes）薄包装——生产路由已改走 upload_archive_path。"""
        with TemporaryDirectory(prefix="agentickb-kb-upload-") as temporary_dir:
            zip_path = Path(temporary_dir) / Path(filename).name
            zip_path.write_bytes(zip_bytes)
            return await self.upload_archive_path(
                kb_id=kb_id, owner_id=owner_id, archive_path=zip_path,
                archive_name=filename,
            )

    async def upload_zip_path(
        self, *, kb_id: str, owner_id: str, zip_path: Path,
        max_archive_bytes: int | None = None,
        max_member_bytes: int | None = None,
        max_members: int | None = None,
    ) -> list[dict[str, Any]]:
        """zip 入口（兼容名）——统一转发 upload_archive_path。"""
        return await self.upload_archive_path(
            kb_id=kb_id, owner_id=owner_id, archive_path=zip_path,
            archive_name=zip_path.name,
            max_archive_bytes=max_archive_bytes,
            max_member_bytes=max_member_bytes,
            max_members=max_members,
        )

    async def upload_archive_path(
        self, *, kb_id: str, owner_id: str, archive_path: Path,
        archive_name: str | None = None,
        max_archive_bytes: int | None = None,
        max_member_bytes: int | None = None,
        max_members: int | None = None,
        persist_archive: bool = False,
        on_progress=None,
        base_directory: str | None = None,
    ) -> list[dict[str, Any]]:
        """归档上传统一入口（批次2b）：.zip/.hdx/.chm 与 zip 同构处理。

        - 解压按扩展分派：.zip/.hdx → zipfile（HedEx 本质是 zip 包 HTML）；
          .chm → 库存 7z 提取器（hh.exe 回退链，容器内已有 7z）
        - **统一以压缩包名建总文件夹**（产品文档.hdx → 「产品文档/」），
          成员保留内部目录结构——多个包互不混
        - base_directory（58号§2.5）：落位前缀——ZIP 上传到指定目录时成员
          落 ``{base_directory}/{压缩包名}/…``；缺省（根目录）仍落
          ``{压缩包名}/…``
        - 解压额度（成员数/单成员/总量）+ 成员流式入库（批次2 通道复用）
        - persist_archive=True 时原始包本体也内容寻址存入对象存储
          （批次2c 决策：可追溯/可重新解压）
        - on_progress(done, total, name) 在每个成员入库后回调（异步任务进度）
        """
        cfg = UploadConfig()
        if max_archive_bytes is None:
            max_archive_bytes = cfg.upload_max_archive_size
        if max_member_bytes is None:
            max_member_bytes = cfg.upload_max_file_size
        if max_members is None:
            max_members = cfg.upload_max_files_per_request

        kb = await self._db.get_kb(kb_id)
        if kb is None:
            raise NotFound(KB_404)
        await self._svc._assert_write(kb_id, owner_id)  # IDOR 防护：写权限校验（admin/owner/editor）
        # codex P2-2（58号二审）：base_directory 解压前复核存在——签票后目录被删时，
        # 普通文件路径会被 assert_directory_exists 拒，而归档的 ensure_folder_path
        # 会把已删目录**重建**（违背"不自动创建目录"契约）。统一在服务层前置拦截
        # （网页+MCP 同修）；{包名}/… 内部子目录仍正常自动创建。
        if base_directory and await self._db.find_folder_by_path(
                kb_id=kb_id, path=base_directory) is None:
            raise ValueError(
                f"目标目录不存在：{base_directory!r}（可能在上传期间被删除；"
                f"请刷新目录后重试）")
        # Archive extraction needs a filesystem, but it is only a transient
        # scratch space.  No extracted path is persisted in asset_documents.
        ext = archive_path.suffix.lower()
        archive_stem = Path(archive_name or archive_path.name).stem or "archive"
        with TemporaryDirectory(prefix="agentickb-kb-upload-") as temporary_dir:
            base = Path(temporary_dir)
            if ext == ".chm":
                # CHM 非 zip：走库存 7z 提取器（hh.exe 回退）。成员数/单成员
                # 上限在入库层强制；解压总量由包体上限（≤500MB）间接约束。
                extract_dir = base / "chm-extracted"
                try:
                    await asyncio.to_thread(extract_chm, archive_path, extract_dir)
                except Exception as exc:
                    raise ValueError(f"CHM 解压失败：{exc}") from exc
                # rel 相对 extract_dir；full 必须以 extract_dir 为基准拼接
                extracted_files = [
                    p.relative_to(extract_dir).as_posix()
                    for p in sorted(extract_dir.rglob("*")) if p.is_file()
                ]
                chm_base = extract_dir
                if max_members is not None and len(extracted_files) > max_members:
                    raise ValueError(
                        f"CHM 成员数 {len(extracted_files)} 超过上限 {max_members}"
                    )
            else:
                result = await asyncio.to_thread(
                    extract_zip, archive_path, base,
                    max_members=max_members,
                    max_member_bytes=max_member_bytes,
                    max_total_bytes=max_archive_bytes,
                )
                if result.error:
                    raise ValueError(result.error)
                extracted_files = result.extracted_files

            # BUG-02：成员整包预检（文档格式 ∪ 资产格式）——置于建目录与
            # 成员入库之前，拒绝时不留任何残留（整包 400，列出越界成员）。
            _reject_disallowed_members(extracted_files)

            # 统一以压缩包名建总文件夹（批次2b 决策）：成员目录 = 包名/内部路径；
            # 58号§2.5：指定目录上传时前缀 base_directory → {目录}/{包名}/…
            base_parts = tuple(
                p for p in (base_directory or "").split("/") if p not in ("", "."))
            all_dirs, members = set(), []
            for rel in extracted_files:
                parts = (*base_parts, archive_stem, *Path(rel).parts)
                members.append(parts)
                if len(parts) > 1:
                    all_dirs.add("/".join(parts[:-1]))
            # 先幂等建齐子目录对应的 kb_folders（否则 UI 按 folder.path 过滤 → 列表空）
            for dp in sorted(all_dirs, key=lambda p: p.count("/")):
                await self._folders.ensure_folder_path(kb_id=kb_id, path=dp, user_id=owner_id)

            docs: list[dict[str, Any]] = []
            failed = 0
            member_base = chm_base if ext == ".chm" else base
            total = len(extracted_files)
            for done, (rel, parts) in enumerate(zip(extracted_files, members), start=1):
                full = (member_base / rel).resolve()
                if not full.is_file():
                    continue
                try:
                    full.relative_to(base)
                except ValueError:
                    continue  # 解压越界，跳过
                try:
                    docs.append(await self.upload_stream(
                        kb_id=kb_id, owner_id=owner_id, filename=parts[-1],
                        stream=_file_chunks(full),
                        directory_path="/".join(parts[:-1]),
                        max_bytes=max_member_bytes,
                    ))
                except UploadTooLarge:
                    failed += 1  # 单成员超限：如实计数，不中断整包
                except (UniqueViolation, Duplicate):
                    continue  # KB 内同名已存在，跳过
                if on_progress is not None:
                    on_progress(done, total, parts[-1])
            if failed:
                import logging
                logging.getLogger(__name__).warning(
                    "archive %s: %d/%d members exceeded size limit",
                    archive_name or archive_path.name, failed, total,
                )
            if persist_archive:
                # 包本体内容寻址归档（不登记为可挖文档，仅对象可追溯）
                import logging
                try:
                    await self._store_source_stream(
                        _file_chunks(archive_path),
                        mime=resolve_upload_mime(
                            archive_name or archive_path.name, None),
                        max_bytes=max_archive_bytes,
                    )
                except Exception:
                    logging.getLogger(__name__).exception(
                        "archive blob persistence failed for %s",
                        archive_name or archive_path.name,
                    )
                    # 归档失败不阻断成员入库结果
            return docs

    # ----------------------------------------------------- read / patch

    async def list_documents(
        self, *, kb_id: str, user_id: str, directory: str | None = None,
        query: str | None = None, directory_prefix: str | None = None,
        status: str | None = None,
        limit: int = 200, offset: int = 0,
    ) -> list[dict[str, Any]]:
        await self._svc._assert_read(kb_id, user_id)
        # 状态由 list_documents_in_kb 内联派生（一条 SQL），不再 N+1。
        # 57 号：query/directory_prefix/status 搜索过滤透传（db 层校验 status 词表）。
        docs = await self._db.list_documents_in_kb(
            kb_id=kb_id, directory=directory, query=query,
            directory_prefix=directory_prefix, status=status,
            limit=limit, offset=offset,
        )
        for d in docs:
            self._fill_meta(d)  # 旧文件 file_size 为空时本地 stat 补（本地磁盘，非远程查询）
        return docs

    async def count_documents(
        self, *, kb_id: str, user_id: str, directory: str | None = None,
        query: str | None = None, directory_prefix: str | None = None,
        status: str | None = None,
    ) -> int:
        await self._svc._assert_read(kb_id, user_id)
        return await self._db.count_documents_in_kb(
            kb_id=kb_id, directory=directory, query=query,
            directory_prefix=directory_prefix, status=status,
        )

    def _fill_meta(self, doc: dict[str, Any]) -> None:
        """file_size 为空（旧文件 / 005 迁移前上传）时，从本地磁盘 stat 补大小+修改时间。

        纯本地 IO（微秒级），不触远程 DB；新上传已带 file_size，直接跳过。
        """
        if doc.get("file_size") is not None or not doc.get("storage_path"):
            return
        try:
            size, mtime = _stat_meta(Path(doc["storage_path"]))
            doc["file_size"] = size
            if not doc.get("modified_at"):
                doc["modified_at"] = mtime
        except OSError:
            pass

    async def _assert_document_read(
        self, doc: dict[str, Any], user_id: str,
    ) -> None:
        """文档级读授权（47 号引用即只读授权）.

        属主库可见走原路径；被任一「用户可见库」引用的文档同样放行只读
        （下载/预览/详情）。写路径（patch/replace/move/delete）不经此判定。
        """
        if await self._db.is_visible(kb_id=doc["kb_id"], user_id=user_id):
            return
        if await self._db.document_readable_by_user(str(doc["id"]), user_id):
            return
        raise Forbidden(DOC_READ_403)

    async def get_document(self, *, document_id: str, user_id: str) -> dict[str, Any]:
        doc = await self._db.get_document_identity(document_id)
        if doc is None:
            raise NotFound(DOC_404)
        await self._assert_document_read(doc, user_id)
        self._fill_meta(doc)
        return doc

    async def delete(self, *, document_id: str, user_id: str) -> None:
        """软删 KB 文档（P08-S1）：盖 deleted_at，不触 FK CASCADE。

        硬删会借 CASCADE 清掉 asset_document_snapshot_links 与
        asset_build_document_snapshots——**改写历史 Build**（P0 事故面）。
        软删后：读面/挖掘取数/Java 检索按 deleted_at IS NULL 过滤退出；
        restore 可恢复；同 document_key 重传会复活该身份行。
        legacy 磁盘分支（storage_path 非 NULL 的老文档）仍清磁盘文件。
        """
        doc = await self._db.get_document_identity(document_id)
        if doc is None:
            raise NotFound(DOC_404)
        kb_id = doc["kb_id"]
        await self._svc._assert_write(kb_id, user_id)
        base = (self._upload_root / kb_id).resolve()
        sp = doc.get("storage_path")
        if sp:
            p = Path(sp)
            try:
                resolved = p.resolve()
                resolved.relative_to(base)  # 越界保护
                if resolved.is_file():
                    resolved.unlink()
            except (ValueError, OSError):
                pass  # 不在库内或已不存在：仍软删 DB 行
        await self._db.soft_delete_document(document_id)

    async def restore(self, *, document_id: str, user_id: str) -> dict[str, Any]:
        """恢复软删文档：身份行与对象指针原样回来。"""
        doc = await self._db.get_document_identity(document_id, include_deleted=True)
        if doc is None:
            raise NotFound(DOC_404)
        await self._svc._assert_write(doc["kb_id"], user_id)
        if doc.get("deleted_at") is None:
            return doc  # 幂等：本来就没删
        try:
            await self._db.clear_document_deleted(document_id)
        except UniqueViolation:
            raise Duplicate("原目录已有同名文件，请先调整位置后恢复。") from None
        restored = await self._db.get_document_identity(document_id)
        assert restored is not None
        return restored

    async def patch_document(
        self, *, document_id: str, user_id: str,
        document_name: str | None = None, document_type: str | None = None,
    ) -> dict[str, Any]:
        doc = await self._db.get_document_identity(document_id)
        if doc is None:
            raise NotFound(DOC_404)
        await self._svc._assert_write(doc["kb_id"], user_id)
        try:
            return await self._db.update_document_identity(
                document_id, document_name=document_name, document_type=document_type,
            )
        except UniqueViolation:
            raise Duplicate("同目录已存在该名称的文件。") from None

    async def replace_content(
        self, *, kb_id: str, document_id: str, user_id: str,
        filename: str, expected_revision: int, stream: AsyncIterator[bytes],
        max_bytes: int | None = None,
    ) -> dict[str, Any]:
        """Replace only the current file; existing snapshots/Builds stay readable."""
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
            raise ValueError("expected_revision must be a non-negative integer")
        doc = await self._db.get_document_identity(document_id)
        if doc is None or doc["kb_id"] != kb_id:
            raise NotFound(DOC_404)
        await self._svc._assert_write(kb_id, user_id)
        if doc.get("content_revision") != expected_revision:
            raise ContentRevisionConflict("文件已发生变化，请刷新后重新选择替换。")
        # Preserve the document name/type: replacing a PDF with XLSX would make
        # its identity, MIME and parser selection disagree.
        suffix = Path(doc["document_name"]).suffix.lower()
        if not filename or Path(filename).suffix.lower() != suffix:
            raise ValueError("替换文件须与当前文件格式相同；其他格式请作为新文件上传。")
        obj = await self._store_source_stream(
            stream, mime=resolve_upload_mime(doc["document_name"], None),
            max_bytes=max_bytes if max_bytes is not None else UploadConfig().upload_max_file_size,
            expect_suffix=suffix,  # 57号D5：开箱检查（同扩展名且魔数相符才收）
        )
        # Recheck authorization after potentially long I/O, then CAS the revision
        # in the database. A concurrent replacement/delete cannot be overwritten.
        await self._svc._assert_write(kb_id, user_id)
        updated = await self._db.replace_document_content(
            document_id, expected_revision=expected_revision,
            expected_document_name=doc["document_name"],
            storage_object_id=obj.id, source_raw_hash=obj.sha256, file_size=obj.size,
        )
        if updated is None:
            raise ContentRevisionConflict("文件已更新或删除，请刷新后重试。")
        return updated

    async def download_object(
        self, *, document_id: str, user_id: str
    ) -> tuple[str, str | None, Any] | None:
        """对象存储文档下载：返回 (文件名, mime, 字节流迭代器)。

        无 ``storage_object_id``（legacy 本地文档）返回 None，调用方回落
        ``download_path`` 的本地文件路径。
        """
        doc = await self._db.get_document_identity(document_id)
        if doc is None:
            raise NotFound(DOC_404)
        await self._assert_document_read(doc, user_id)
        if not doc.get("storage_object_id"):
            return None
        if self._object_store is None or self._storage_objects is None:
            raise RuntimeError("KB object storage is not configured")
        record = await self._storage_objects.get(doc["storage_object_id"])
        if record is None or record.state != "AVAILABLE":
            raise NotFound(DOC_404)
        from knowledge_mining.mining.contracts.storage.types import (
            ObjectLocation,
        )

        stream = self._object_store.get_stream(ObjectLocation(
            bucket=record.bucket, object_key=record.object_key,
            version_id=record.object_version_id,
        ))
        return doc.get("document_name") or "document", record.mime, stream

    async def presign_document(
        self, *, document_id: str, user_id: str, expires_in: int = 600
    ) -> tuple[str, str | None, str] | None:
        """对象文档预签名 URL：浏览器直连 MinIO 按需（Range）加载。

        大文件（如十几 MB 的 PDF）在线预览若经"后端全量转发→前端 Blob"
        两跳全量下载，首屏极卡；预签名 URL 让 iframe/img 直接指向对象
        存储浏览器自带的分页按需加载（首屏只拉第一页字节）。鉴权在本
        方法（KB 成员可见性），URL 本身短时效（默认 10 分钟）自失效。
        无 ``storage_object_id``（legacy 本地文档）返回 None 走回落。
        """
        doc = await self._db.get_document_identity(document_id)
        if doc is None:
            raise NotFound(DOC_404)
        await self._assert_document_read(doc, user_id)
        if not doc.get("storage_object_id"):
            return None
        if self._object_store is None or self._storage_objects is None:
            raise RuntimeError("KB object storage is not configured")
        record = await self._storage_objects.get(doc["storage_object_id"])
        if record is None or record.state != "AVAILABLE":
            raise NotFound(DOC_404)
        from knowledge_mining.mining.contracts.storage.types import (
            ObjectLocation,
        )

        access = await self._object_store.presign_get(
            ObjectLocation(
                bucket=record.bucket, object_key=record.object_key,
                version_id=record.object_version_id,
            ),
            expires_in_seconds=expires_in,
        )
        name = doc.get("document_name") or "document"
        return name, record.mime, access.url

    async def download_path(self, *, document_id: str, user_id: str) -> Path:
        doc = await self._db.get_document_identity(document_id)
        if doc is None:
            raise NotFound(DOC_404)
        await self._assert_document_read(doc, user_id)
        p = Path(doc["storage_path"])
        base = (self._upload_root / doc["kb_id"]).resolve()
        try:
            p.resolve().relative_to(base)
        except ValueError as exc:
            raise NotFound(DOC_404) from exc
        if not p.exists():
            raise NotFound(DOC_404)
        return p
