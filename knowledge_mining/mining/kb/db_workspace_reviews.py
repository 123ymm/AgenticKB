"""依据与问题处理记录仓储；记录只追加，不能覆盖已有人工审阅历史。"""
from contextlib import asynccontextmanager
from uuid import uuid4
from psycopg.types.json import Jsonb


class WorkspaceReviewsSession:
    async def kb_source_readable(self, user_id, kb_id, document_ids):
        if not kb_id or not document_ids:
            return False
        # 复用知识库正式授权逻辑，借用当前事务连接，不额外占用连接池。
        from .db import KbDB
        conn = self._conn

        class BorrowedPool:
            @asynccontextmanager
            async def connection(self):
                yield conn

        kb = KbDB(BorrowedPool())
        for document_id in document_ids:
            doc = await (await conn.execute(
                'SELECT id,kb_id FROM asset_documents WHERE id=%s AND deleted_at IS NULL', (document_id,),
            )).fetchone()
            if not doc:
                return False
            if not await kb.is_visible(kb_id=doc['kb_id'], user_id=user_id):
                if not await kb.document_readable_by_user(str(document_id), user_id):
                    return False
        return True

    async def source_row(self, table_id, row):
        return await (await self._conn.execute(
            'SELECT * FROM kb_workspace_table_rows WHERE table_id=%s AND source_row=%s', (table_id, row),
        )).fetchone()

    async def reviews(self, workspace_id, table_id):
        return await (await self._conn.execute(
            """SELECT * FROM kb_workspace_reviews WHERE workspace_id=%s AND table_id=%s
            ORDER BY created_at,review_id""", (workspace_id, table_id),
        )).fetchall()

    async def add_review(self, workspace_id, table_id, kind, issue_key, action, note, detail, user_id):
        return await (await self._conn.execute(
            """INSERT INTO kb_workspace_reviews
            (review_id,workspace_id,table_id,kind,issue_key,action,note,detail,created_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (str(uuid4()), workspace_id, table_id, kind, issue_key, action, note, Jsonb(detail), user_id),
        )).fetchone()

    async def source_failures(self, workspace_id, table_id):
        return await (await self._conn.execute(
            """SELECT r.step_id,r.error,r.config_version FROM kb_workspace_steps s
            JOIN LATERAL (SELECT * FROM kb_workspace_step_runs WHERE step_id=s.step_id
              AND COALESCE(config->>'_is_preview','false') <> 'true'
              ORDER BY created_at DESC LIMIT 1) r ON true
            WHERE s.workspace_id=%s AND r.input_table_id=%s AND r.status='failed'
              AND r.config_version=s.version""", (workspace_id, table_id),
        )).fetchall()
