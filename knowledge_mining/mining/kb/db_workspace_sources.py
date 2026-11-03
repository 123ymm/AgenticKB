"""工作区输入表仓储：仅负责 SQL，写操作由服务层锁定工作区后调用。"""
from contextlib import asynccontextmanager

from psycopg.types.json import Jsonb

from knowledge_mining.mining.kb.db_workspaces import WorkspaceDB, WorkspaceSession
from .db_workspace_executions import WorkspaceExecutionsSession
from .db_workspace_reviews import WorkspaceReviewsSession


class WorkspaceSourcesDB(WorkspaceDB):
    @asynccontextmanager
    async def transaction(self):
        async with self._pool.connection() as conn:
            async with conn.transaction():
                yield WorkspaceSourcesSession(conn)


class WorkspaceSourcesSession(WorkspaceSession, WorkspaceExecutionsSession, WorkspaceReviewsSession):
    async def delivered_step(self, workspace_id, step_id, output_key='main'):
        return await (await self._conn.execute(
            """SELECT 1 FROM kb_workspace_tables WHERE workspace_id=%s
            AND source_ref->'processing'->>'step_id'=%s
            AND COALESCE(source_ref->'processing'->>'output_key','main')=%s
            AND source_ref ? 'artifact_delivery' LIMIT 1""", (workspace_id, step_id, output_key),
        )).fetchone()

    async def create_artifact_draft(self, workspace_id, source, columns, rows, title, user_id):
        """与工作区锁共用事务，原子创建私有草稿并绑定来源快照。"""
        from uuid import uuid4
        artifact_id = 'art_' + uuid4().hex
        await self._conn.execute(
            """INSERT INTO kb_artifacts
            (artifact_id,domain_id,kind,title,owner_user_id,visibility,status,current_revision,draft_open)
            SELECT %s,domain_id,'table',%s,%s,'private','draft',0,true
            FROM kb_workspaces WHERE workspace_id=%s""", (artifact_id, title, user_id, workspace_id),
        )
        await self._conn.execute(
            "INSERT INTO kb_artifact_members(artifact_id,user_id,role) VALUES (%s,%s,'owner')",
            (artifact_id, user_id),
        )
        async with self._conn.cursor() as cursor:
            await cursor.executemany(
                """INSERT INTO kb_table_columns(artifact_id,column_id,column_name,column_type,ordinal)
                VALUES (%s,%s,%s,%s,%s)""",
                [(artifact_id, c['column_id'], c['name'], c['type'], i) for i, c in enumerate(columns)],
            )
            await cursor.executemany(
                """INSERT INTO kb_table_rows(artifact_id,revision,row_key,data,provenance,ordinal,updated_by)
                VALUES (%s,0,%s,%s,%s,%s,%s)""",
                [(artifact_id, uuid4().hex, Jsonb(row['data']), Jsonb([{
                    'workspace_id': workspace_id, 'table_id': source['table_id'],
                    'source_row': row['source_row'], 'source_ref': source['source_ref'],
                }]), i, user_id) for i, row in enumerate(rows)],
            )
        await self._conn.execute(
            "UPDATE kb_workspace_tables SET source_ref=source_ref || %s::jsonb WHERE table_id=%s",
            (Jsonb({'artifact_delivery': {'artifact_id': artifact_id, 'created_by': user_id}}), source['table_id']),
        )
        await self.touch(workspace_id)
        return artifact_id

    async def steps(self, workspace_id):
        return await (await self._conn.execute(
            """SELECT s.*, r.status AS last_status, r.config_version AS last_version, r.error AS last_error,
            output.source_ref->'processing'->>'secondary_table_id' AS executed_secondary_id,
            output.source_ref->'processing'->'outputs' AS latest_outputs
            FROM kb_workspace_steps s LEFT JOIN kb_workspace_tables output ON output.table_id=s.latest_table_id
            LEFT JOIN LATERAL (
              SELECT status,config_version,error FROM kb_workspace_step_runs
              WHERE step_id=s.step_id AND COALESCE(config->>'_is_preview','false') <> 'true'
              ORDER BY created_at DESC LIMIT 1
            ) r ON true WHERE s.workspace_id=%s ORDER BY s.created_at,s.step_id""",
            (workspace_id,),
        )).fetchall()

    async def save_step(self, workspace_id, step_id, body, table_id, parent_id, update):
        if update:
            query = """UPDATE kb_workspace_steps SET title=%s,operator=%s,config=%s,
                input_table_id=%s,parent_step_id=%s,version=version+1 WHERE workspace_id=%s AND step_id=%s RETURNING *"""
            values = (body['title'].strip(), body['operator'], Jsonb(body['config']), table_id, parent_id, workspace_id, step_id)
        else:
            query = """INSERT INTO kb_workspace_steps
                (title,operator,config,workspace_id,step_id,input_table_id,parent_step_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *"""
            values = (body['title'].strip(), body['operator'], Jsonb(body['config']), workspace_id, step_id, table_id, parent_id)
        row = await (await self._conn.execute(query, values)).fetchone()
        await self.touch(workspace_id)
        return row

    async def step_runs(self, workspace_id, step_id):
        return await (await self._conn.execute(
            """SELECT * FROM kb_workspace_step_runs WHERE workspace_id=%s AND step_id=%s
            ORDER BY created_at DESC LIMIT 100""", (workspace_id, step_id),
        )).fetchall()

    async def record_step_run(self, workspace_id, step, input_id, output_id, error=None, *, secondary_id=None, outputs=None):
        from uuid import uuid4
        await self._conn.execute(
            """INSERT INTO kb_workspace_step_runs
            (run_id,workspace_id,step_id,config_version,config,input_table_id,output_table_id,status,error)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (str(uuid4()), workspace_id, step['step_id'], step['version'], Jsonb({
                **step['config'], '_is_preview': False,
                '_resolved_secondary_table_id': secondary_id, '_outputs': outputs or {}}),
             input_id, output_id, 'failed' if error else 'completed', error),
        )
        if output_id:
            await self._conn.execute(
                """UPDATE kb_workspace_steps SET latest_table_id=%s,executed_version=%s,executed_input_id=%s
                WHERE step_id=%s""", (output_id, step['version'], input_id, step['step_id']),
            )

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
        # 新快照不继承旧快照的交付绑定，防止误指向上一份制品。
        record = {**record, 'source_ref': {k: v for k, v in record.get('source_ref', {}).items()
                                         if k != 'artifact_delivery'}}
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
        for row in rows:
            for change in row.get('_manual_changes', []):
                await self.add_review(record['workspace_id'], record['table_id'], 'correction', None,
                    'corrected', change['reason'], change, change.get('changed_by') or record['created_by'])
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
        if await self.execution_references_table(workspace_id, table_id):
            return True
        referenced = await (await self._conn.execute(
            """SELECT 1 FROM kb_workspace_steps WHERE workspace_id=%s
            AND (input_table_id=%s OR latest_table_id=%s OR config->>'secondary_table_id'=%s)
            UNION ALL SELECT 1 FROM kb_workspace_step_runs WHERE workspace_id=%s
            AND (input_table_id=%s OR output_table_id=%s OR config->>'_resolved_secondary_table_id'=%s
                 OR EXISTS (SELECT 1 FROM jsonb_each(COALESCE(config->'_outputs','{}'::jsonb)) o
                            WHERE o.value->>'table_id'=%s)) LIMIT 1""",
            (workspace_id, table_id, table_id, table_id, workspace_id, table_id, table_id, table_id, table_id),
        )).fetchone()
        if referenced: return referenced
        return await (await self._conn.execute(
            """SELECT 1 FROM kb_workspace_tables WHERE workspace_id=%s AND deleted_at IS NULL
            AND (source_ref->'processing'->>'parent_table_id'=%s
                 OR source_ref->'processing'->>'secondary_table_id'=%s
                 OR source_ref->'processing'->'config'->>'secondary_table_id'=%s) LIMIT 1""",
            (workspace_id, table_id, table_id, table_id),
        )).fetchone()

    async def remove_table(self, workspace_id, table_id):
        # 保留幂等键，重试旧导入不会重新创建已经移除的输入表。
        await self._conn.execute("DELETE FROM kb_workspace_table_rows WHERE table_id=%s", (table_id,))
        await self._conn.execute("UPDATE kb_workspace_tables SET deleted_at=now() WHERE table_id=%s", (table_id,))
        await self.touch(workspace_id)
