"""工作区业务规则：域授权、负责人权限、归档状态和版本冲突。"""
from knowledge_mining.mining.infra.domain_pack import resolve_domain


class WorkspaceError(Exception):
    """工作区业务异常基类，由路由层统一转换为 HTTP 响应。"""


class WorkspaceNotFound(WorkspaceError):
    """记录不存在或用户不可见；统一响应以避免泄露工作区是否存在。"""


class WorkspaceInputError(WorkspaceError):
    """输入资料与加工配置错误；不依赖 Excel 解析或对象存储。"""
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class WorkspaceVersionConflict(WorkspaceError):
    """客户端版本落后于数据库，必须刷新后再提交修改。"""


class WorkspaceArchived(WorkspaceError):
    """已归档工作区不能编辑名称和用途，需先恢复。"""


class WorkspaceService:
    """编排业务检查；每个操作使用仓储提供的独立事务会话。"""
    def __init__(self, db):
        self._db = db

    async def _domain_access(self, tx, user, domain):
        """确认域启用且用户有访问权，返回是否具备管理员权限。

        普通用户和域管理员必须保有域绑定；站点管理员可跨域管理。
        每次现查绑定，避免撤销权限后仍凭旧会话访问。
        """
        try:
            resolve_domain(domain)
        except (KeyError, ValueError):
            raise WorkspaceNotFound() from None
        role = await tx.domain_role(user["id"], domain)
        if role is None and user.get("site_role") != "admin":
            raise WorkspaceNotFound()
        return user.get("site_role") == "admin" or role == "admin"

    async def _workspace(self, tx, user, workspace_id, *, for_update=False):
        """读取并授权：当前仅允许负责人或管理员；写操作同时锁定记录。"""
        row = await tx.get(workspace_id, for_update=for_update)
        if not row:
            raise WorkspaceNotFound()
        admin = await self._domain_access(tx, user, row["domain_id"])
        if not admin and row["owner_user_id"] != user["id"]:
            raise WorkspaceNotFound()
        return row

    async def list_workspaces(self, user, domain_id, status, q, offset, limit):
        """按域和状态分页查询；普通用户仅返回本人负责的工作区。"""
        async with self._db.transaction() as tx:
            admin = await self._domain_access(tx, user, domain_id)
            return {"items": await tx.list(domain_id, status, admin, user["id"], q, offset, limit)}

    async def create_workspace(self, user, domain_id, title, description):
        """验证目标域后创建登记，当前用户成为负责人。"""
        async with self._db.transaction() as tx:
            await self._domain_access(tx, user, domain_id)
            return await tx.create(domain_id, title, description, user["id"])

    async def get_workspace(self, user, workspace_id):
        """读取可见工作区的元数据，普通读取不加写行锁。"""
        async with self._db.transaction() as tx:
            return await self._workspace(tx, user, workspace_id)

    async def edit_workspace(self, user, workspace_id, title, description, version):
        """锁行后检查权限、版本和状态，再保存元数据。

        检查与更新必须共用 tx；拆开事务会允许并发请求覆盖彼此的修改。
        异常从事务上下文抛出时，由仓储自动回滚。
        """
        async with self._db.transaction() as tx:
            row = await self._workspace(tx, user, workspace_id, for_update=True)
            if row["version"] != version:
                raise WorkspaceVersionConflict()
            if row["status"] != "active":
                raise WorkspaceArchived()
            return await tx.update_metadata(workspace_id, title, description)

    async def change_status(self, user, workspace_id, action, version):
        """在版本匹配时归档或恢复；只改变工作区状态，不操作知识制品。"""
        if action not in {"archive", "restore"}:
            raise WorkspaceNotFound()
        async with self._db.transaction() as tx:
            row = await self._workspace(tx, user, workspace_id, for_update=True)
            if row["version"] != version:
                raise WorkspaceVersionConflict()
            return await tx.set_archived(workspace_id, action == "archive", user["id"])
