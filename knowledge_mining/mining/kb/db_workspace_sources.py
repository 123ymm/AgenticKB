"""工作区输入表仓储：仅负责 SQL，写操作由服务层锁定工作区后调用。"""
from contextlib import asynccontextmanager

from psycopg.types.json import Jsonb

from knowledge_mining.mining.kb.db_workspaces import WorkspaceDB, WorkspaceSession


class WorkspaceSourcesDB(WorkspaceDB):
    @asynccontextmanager
    async def transaction(self):
        async with self._pool.connection() as conn:
            async with conn.transaction():
                yield WorkspaceSourcesSession(conn)


class WorkspaceSourcesSession(WorkspaceSession):
    async def create_upload(self, upload):
        await self._conn.execute(
            """INSERT INTO kb_workspace_uploads
            (upload_id,workspace_id,uploaded_by,file_name,bucket,object_key,sha256,size_bytes,sheets_json)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            tuple(upload[k] for k in ("upload_id", "workspace_id", "uploaded_by", "file_name",
                                     "bucket", "object_key", "sha256", "size_bytes")) + (Jsonb(upload["sheets"]),),
        )

    async def finish_upload(self, upload_id, object_version):
        return await (await self._conn.execute(
            """UPDATE kb_workspace_uploads SET state='ready',object_version=%s
            WHERE upload_id=%s RETURNING *""", (object_version, upload_id),
        )).fetchone()

    async def get_upload(self, workspace_id, upload_id):
        return await (await self._conn.execute(
            """SELECT u.*, (u.expires_at > now() OR EXISTS (
                SELECT 1 FROM kb_workspace_tables t WHERE t.upload_id=u.upload_id AND t.deleted_at IS NULL
            )) AS usable FROM kb_workspace_uploads u WHERE workspace_id=%s AND upload_id=%s""",
            (workspace_id, upload_id),
        )).fetchone()

    async def list_uploads(self, workspace_id):
        return await (await self._conn.execute(
            """SELECT upload_id,file_name,sheets_json,expires_at FROM kb_workspace_uploads u
            WHERE workspace_id=%s AND state='ready' AND (expires_at>now() OR EXISTS (
                SELECT 1 FROM kb_workspace_tables t WHERE t.upload_id=u.upload_id AND t.deleted_at IS NULL
            )) ORDER BY created_at DESC LIMIT 100""", (workspace_id,),
        )).fetchall()

    async def pending_count(self, workspace_id, user_id):
        row = await (await self._conn.execute(
            """SELECT count(*) AS count FROM kb_workspace_uploads u
            WHERE workspace_id=%s AND uploaded_by=%s AND expires_at>now()
            AND NOT EXISTS (SELECT 1 FROM kb_workspace_tables t WHERE t.upload_id=u.upload_id AND t.deleted_at IS NULL)""",
            (workspace_id, user_id),
        )).fetchone()
        return row["count"]

    async def expired_uploads(self, workspace_id):
        # 只回收不再被活动表引用的对象；保留上传账与表墓碑用于幂等重试。
        return await (await self._conn.execute(
            """SELECT * FROM kb_workspace_uploads u WHERE workspace_id=%s AND expires_at<=now() AND state<>'removed'
            AND NOT EXISTS (SELECT 1 FROM kb_workspace_tables t WHERE t.upload_id=u.upload_id AND t.deleted_at IS NULL)
            ORDER BY expires_at LIMIT 10""", (workspace_id,),
        )).fetchall()

    async def delete_upload(self, upload_id):
        await self._conn.execute("UPDATE kb_workspace_uploads SET state='removed' WHERE upload_id=%s", (upload_id,))

    async def find_request(self, workspace_id, key):
        return await (await self._conn.execute(
            "SELECT * FROM kb_workspace_tables WHERE workspace_id=%s AND idempotency_key=%s",
            (workspace_id, key),
        )).fetchone()

    async def create_table(self, record, rows):
        result = await (await self._conn.execute(
            """INSERT INTO kb_workspace_tables
            (table_id,workspace_id,upload_id,source_kind,source_ref,title,sheet_name,header_row,
             schema_json,warnings_json,row_count,idempotency_key,request_hash,created_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (record["table_id"], record["workspace_id"], record.get("upload_id"),
             record.get("source_kind", "excel"), Jsonb(record.get("source_ref", {})),
             record["title"], record["sheet_name"], record["header_row"],
             Jsonb(record["columns"]), Jsonb(record["warnings"]), len(rows),
             record["idempotency_key"], record["request_hash"], record["created_by"]),
        )).fetchone()
        # 元信息和全部行共用事务；批量写失败时不会留下半张表。
        async with self._conn.cursor() as cursor:
            await cursor.executemany(
                """INSERT INTO kb_workspace_table_rows(table_id,row_id,ordinal,source_row,data)
                VALUES (%s,%s,%s,%s,%s)""",
                [(record["table_id"], f"r{row['source_row']}", i, row["source_row"], Jsonb(row["data"]))
                 for i, row in enumerate(rows)],
            )
        await self.touch(record["workspace_id"])
        return result

    async def touch(self, workspace_id):
        await self._conn.execute(
            "UPDATE kb_workspaces SET updated_at=now(),version=version+1 WHERE workspace_id=%s", (workspace_id,),
        )

    async def list_tables(self, workspace_id, offset, limit):
        rows = await (await self._conn.execute(
            """SELECT t.*,COALESCE(u.file_name,t.source_ref->>'source_label') AS file_name
            FROM kb_workspace_tables t LEFT JOIN kb_workspace_uploads u USING(upload_id)
            WHERE t.workspace_id=%s AND deleted_at IS NULL ORDER BY t.created_at,t.table_id LIMIT %s OFFSET %s""",
            (workspace_id, limit, offset),
        )).fetchall()
        total = await (await self._conn.execute(
            "SELECT count(*) AS count FROM kb_workspace_tables WHERE workspace_id=%s AND deleted_at IS NULL",
            (workspace_id,),
        )).fetchone()
        return {"items": rows, "total": total["count"]}

    async def get_table(self, workspace_id, table_id):
        return await (await self._conn.execute(
            """SELECT t.*,COALESCE(u.file_name,t.source_ref->>'source_label') AS file_name
            FROM kb_workspace_tables t LEFT JOIN kb_workspace_uploads u USING(upload_id)
            WHERE t.workspace_id=%s AND table_id=%s AND deleted_at IS NULL""", (workspace_id, table_id),
        )).fetchone()

    async def rows(self, table_id, offset, limit):
        return await (await self._conn.execute(
            "SELECT * FROM kb_workspace_table_rows WHERE table_id=%s ORDER BY ordinal LIMIT %s OFFSET %s",
            (table_id, limit, offset),
        )).fetchall()

    async def has_processing_children(self, workspace_id, table_id):
        """仍有下游结果时保留父表，使历史链路能够完整回看。"""
        return await (await self._conn.execute(
            """SELECT 1 FROM kb_workspace_tables WHERE workspace_id=%s AND deleted_at IS NULL
            AND source_ref->'processing'->>'parent_table_id'=%s LIMIT 1""",
            (workspace_id, table_id),
        )).fetchone()

    async def remove_table(self, workspace_id, table_id):
        # 保留幂等键，重试旧导入不会重新创建已经移除的输入表。
        await self._conn.execute("DELETE FROM kb_workspace_table_rows WHERE table_id=%s", (table_id,))
        await self._conn.execute("UPDATE kb_workspace_tables SET deleted_at=now() WHERE table_id=%s", (table_id,))
        await self.touch(workspace_id)
