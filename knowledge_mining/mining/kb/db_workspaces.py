"""工作区 SQL 仓储；事务会话让授权、行锁、检查和写入共用连接。"""
from contextlib import asynccontextmanager
from uuid import uuid4


class WorkspaceDB:
    """持有连接池，为服务层提供事务入口，不在此判断用户权限。"""
    def __init__(self, pool):
        self._pool = pool

    @asynccontextmanager
    async def transaction(self):
        """创建绑定同一连接的会话：正常退出提交，异常退出回滚并释放锁。"""
        async with self._pool.connection() as conn:
            async with conn.transaction():
                yield WorkspaceSession(conn)


class WorkspaceSession:
    """仅在 WorkspaceDB.transaction() 上下文内使用的 SQL 操作集合。"""
    def __init__(self, conn):
        self._conn = conn

    async def domain_role(self, user_id, domain):
        """读取用户当前的域角色；没有绑定时返回 None。"""
        row = await (await self._conn.execute(
            "SELECT domain_role FROM user_domains WHERE user_id=%s AND domain=%s",
            (user_id, domain),
        )).fetchone()
        return row["domain_role"] if row else None

    async def get(self, workspace_id, *, for_update=False):
        """读取记录；写操作传 for_update=True，行锁保持到事务结束。"""
        sql = "SELECT * FROM kb_workspaces WHERE workspace_id=%s"
        if for_update:
            sql += " FOR UPDATE"
        return await (await self._conn.execute(sql, (workspace_id,))).fetchone()

    async def list(self, domain_id, status, admin, user_id, q, offset, limit):
        """按服务层已判定的可见范围查询；相同更新时间按 ID 稳定排序。"""
        return await (await self._conn.execute(
            """SELECT * FROM kb_workspaces WHERE domain_id=%s AND status=%s
            AND (%s OR owner_user_id=%s) AND strpos(lower(title),lower(%s))>0
            ORDER BY updated_at DESC,workspace_id LIMIT %s OFFSET %s""",
            (domain_id, status, admin, user_id, q, limit, offset),
        )).fetchall()

    async def create(self, domain_id, title, description, user_id):
        """生成工作区 ID 并插入，初始状态、版本和时间使用数据库默认值。"""
        return await (await self._conn.execute(
            """INSERT INTO kb_workspaces(workspace_id,domain_id,title,description,owner_user_id)
            VALUES (%s,%s,%s,%s,%s) RETURNING *""",
            (str(uuid4()), domain_id, title, description, user_id),
        )).fetchone()

    async def update_metadata(self, workspace_id, title, description):
        """保存名称与用途并递增版本；调用前须在本事务中锁行并通过业务检查。"""
        return await (await self._conn.execute(
            """UPDATE kb_workspaces SET title=%s,description=%s,version=version+1,
            updated_at=now() WHERE workspace_id=%s RETURNING *""",
            (title, description, workspace_id),
        )).fetchone()

    async def set_archived(self, workspace_id, archived, user_id):
        """更新状态及归档记录；恢复时清空归档信息，调用前须锁行并校验版本。"""
        return await (await self._conn.execute(
            """UPDATE kb_workspaces SET status=%s,version=version+1,updated_at=now(),
            archived_at=CASE WHEN %s THEN now() ELSE NULL END,archived_by=%s
            WHERE workspace_id=%s RETURNING *""",
            ("archived" if archived else "active", archived,
             user_id if archived else None, workspace_id),
        )).fetchone()
