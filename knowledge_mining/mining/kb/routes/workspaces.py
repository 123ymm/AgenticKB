"""工作区 HTTP 接口：请求校验、依赖注入和业务错误翻译。"""
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field, field_validator

from knowledge_mining.mining.kb.auth import current_user
from knowledge_mining.mining.kb.deps import (
    get_workspace_excel_service,
    get_workspace_kb_service,
    get_workspace_service,
    get_workspace_steps_service,
    get_workspace_reviews_service,
    get_workspace_executions_service,
    get_workspace_delivery_service,
)
from knowledge_mining.mining.kb.services.workspace_service import (
    WorkspaceService, WorkspaceError, WorkspaceNotFound, WorkspaceVersionConflict, WorkspaceArchived,
)
from knowledge_mining.mining.kb.services.workspace_excel_parser import MAX_UPLOAD_BYTES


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


class ExcelPreview(BaseModel):
    """预览请求：工作表名与表头所在的 Excel 物理行号。"""
    sheet: str = Field(min_length=1, max_length=255)
    header_row: int = Field(default=1, ge=1, le=10_000)


class ExcelConfirm(ExcelPreview):
    """确认请求：把一次上传中的工作表固化为工作区独立输入表。"""
    title: str = Field(min_length=1, max_length=100)
    column_names: list[Annotated[str, Field(min_length=1, max_length=200)]] | None = Field(
        default=None, max_length=200,
    )
    idempotency_key: str = Field(min_length=8, max_length=128)

    @field_validator("title")
    @classmethod
    def trim_input_title(cls, value):
        if not value.strip():
            raise ValueError("输入表名称不能为空")
        return value.strip()


class ProcessTable(BaseModel):
    """加工请求：配置随结果保存；同一幂等键重试返回已有快照。"""
    operator: str = Field(pattern='^(filter|select|rename|deduplicate)$')
    config: dict = Field(default_factory=dict)
    title: str = Field(min_length=1, max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=128)
    preview: bool = True


class RerunChain(BaseModel):
    """一次加工链运行的幂等键，网络重试必须沿用原键。"""
    idempotency_key: str = Field(min_length=8, max_length=128)


class StepConfig(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    operator: str = Field(pattern='^(filter|select|rename|deduplicate|normalize|merge|join|sections|expand|extract|manual)$')
    config: dict = Field(default_factory=dict)
    version: int = Field(default=1, ge=1)
    input_table_id: str | None = None
    parent_step_id: str | None = None


class DeliverResult(BaseModel):
    title: str = Field(default='', max_length=200)
    preview: bool = True


class KnowledgeBaseSelection(BaseModel):
    """知识库目录预览/确认共用的文件选择。"""
    kb_id: str = Field(min_length=1, max_length=128)
    folder_id: str | None = Field(default=None, max_length=128)
    document_ids: list[str] = Field(min_length=1, max_length=500)


class KnowledgeBaseConfirm(KnowledgeBaseSelection):
    """把所选知识库文件固化为工作区输入表。"""
    title: str = Field(min_length=1, max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @field_validator("title")
    @classmethod
    def trim_kb_title(cls, value):
        if not value.strip():
            raise ValueError("输入表名称不能为空")
        return value.strip()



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


@contextmanager
def _map_input_errors():
    """翻译 Excel 输入来源的稳定错误码，供前端给出可操作提示。"""
    try:
        with _map_errors():
            yield
    except WorkspaceError as exc:
        code = getattr(exc, "code", None)
        if not code:
            raise
        status = {
            "file_too_large": 413,
            "unsupported_file_type": 415,
            "too_many_pending_uploads": 429,
            "excel_parse_timeout": 504,
            "object_store_timeout": 504,
            "storage_unavailable": 503,
            "upload_object_missing": 410,
            "idempotency_conflict": 409,
            "table_removed": 409,
            "upload_expired": 410,
        }.get(code, 400)
        raise HTTPException(status, code) from None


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


@router.post("/{workspace_id}/inputs/excel/uploads", status_code=201)
async def upload_excel(
    workspace_id: str,
    file: UploadFile = File(...),
    user=Depends(current_user),
    svc=Depends(get_workspace_excel_service),
):
    """上传一个 Excel 文件并返回 upload_id 与工作表目录。

    当前接受 .xlsx/.xls，单文件不超过 20MB。原文件进入对象存储的工作区专用随机键，
    一小时内未确认成输入表会由后续请求惰性回收。此步骤不创建输入表。
    """
    file_name = file.filename or ""
    if not file_name.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(415, "unsupported_file_type")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    with _map_input_errors():
        return await svc.upload(user, workspace_id, file_name, content)


@router.get("/{workspace_id}/inputs/excel/uploads")
async def list_excel_uploads(
    workspace_id: str,
    user=Depends(current_user),
    svc=Depends(get_workspace_excel_service),
):
    """列出仍可预览或已被活动输入表引用的 Excel 上传登记。"""
    with _map_input_errors():
        return await svc.uploads(user, workspace_id)


@router.post("/{workspace_id}/inputs/excel/uploads/{upload_id}/preview")
async def preview_excel(
    workspace_id: str,
    upload_id: str,
    body: ExcelPreview,
    user=Depends(current_user),
    svc=Depends(get_workspace_excel_service),
):
    """按工作表和表头行解析 Excel，返回列类型、警告与最多 50 行样例。"""
    with _map_input_errors():
        return await svc.preview(user, workspace_id, upload_id, body.sheet, body.header_row)


@router.post("/{workspace_id}/inputs/excel/uploads/{upload_id}/confirm", status_code=201)
async def confirm_excel(
    workspace_id: str,
    upload_id: str,
    body: ExcelConfirm,
    user=Depends(current_user),
    svc=Depends(get_workspace_excel_service),
):
    """确认预览配置并原子创建输入表及全部数据行。

    idempotency_key 由客户端为一次确认动作生成；网络重试使用同一键只会返回原表。
    同一键配不同参数返回 409，避免误把两次导入合并。
    """
    with _map_input_errors():
        return await svc.confirm(
            user, workspace_id, upload_id, body.sheet, body.header_row,
            body.title, body.column_names, body.idempotency_key,
        )


@router.get("/{workspace_id}/input-tables")
async def list_input_tables(
    workspace_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    user=Depends(current_user),
    svc=Depends(get_workspace_excel_service),
):
    """分页列出工作区当前有效的输入表，按创建时间排列。"""
    with _map_input_errors():
        return await svc.tables(user, workspace_id, offset, limit)


@router.get("/{workspace_id}/input-tables/{table_id}")
async def get_input_table(
    workspace_id: str,
    table_id: str,
    user=Depends(current_user),
    svc=Depends(get_workspace_excel_service),
):
    """读取输入表元数据、来源文件、列定义和导入警告。"""
    with _map_input_errors():
        return await svc.table(user, workspace_id, table_id)


@router.get("/{workspace_id}/input-tables/{table_id}/rows")
async def list_input_table_rows(
    workspace_id: str,
    table_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    user=Depends(current_user),
    svc=Depends(get_workspace_excel_service),
):
    """分页读取输入表数据行；data 使用稳定 column_id 作为键。"""
    with _map_input_errors():
        return await svc.table(user, workspace_id, table_id, offset=offset, limit=limit)


@router.delete("/{workspace_id}/input-tables/{table_id}", status_code=204)
async def remove_input_table(
    workspace_id: str,
    table_id: str,
    user=Depends(current_user),
    svc=Depends(get_workspace_excel_service),
):
    """软移除输入表并删除其行；原上传在不再被引用且过期后回收。"""
    with _map_input_errors():
        await svc.remove(user, workspace_id, table_id)


@router.get("/{workspace_id}/inputs/kb/catalog")
async def list_workspace_kbs(
    workspace_id: str,
    user=Depends(current_user),
    svc=Depends(get_workspace_kb_service),
):
    """列出当前用户在工作区所属知识域可见的知识库。"""
    with _map_input_errors():
        return {"items": await svc.visible_kbs(user, workspace_id)}


@router.get("/{workspace_id}/inputs/kb/{kb_id}/folders")
async def list_workspace_kb_folders(
    workspace_id: str,
    kb_id: str,
    user=Depends(current_user),
    svc=Depends(get_workspace_kb_service),
):
    """列出知识库目录；权限由工作区域和 KB 可见性共同决定。"""
    with _map_input_errors():
        return {"items": await svc.folders(user, workspace_id, kb_id)}


@router.get("/{workspace_id}/inputs/kb/{kb_id}/documents")
async def list_workspace_kb_documents(
    workspace_id: str,
    kb_id: str,
    folder_id: str | None = Query(None, max_length=128),
    user=Depends(current_user),
    svc=Depends(get_workspace_kb_service),
):
    """列出所选目录下的知识库文件，供前端勾选输入资料。"""
    with _map_input_errors():
        return {"items": await svc.documents(user, workspace_id, kb_id, folder_id)}


@router.post("/{workspace_id}/inputs/kb/preview")
async def preview_workspace_kb(
    workspace_id: str,
    body: KnowledgeBaseSelection,
    user=Depends(current_user),
    svc=Depends(get_workspace_kb_service),
):
    """预览所选知识库文件将形成的输入表行。"""
    with _map_input_errors():
        return await svc.preview(user, workspace_id, body.kb_id, body.document_ids)


@router.post("/{workspace_id}/inputs/kb/confirm", status_code=201)
async def confirm_workspace_kb(
    workspace_id: str,
    body: KnowledgeBaseConfirm,
    user=Depends(current_user),
    svc=Depends(get_workspace_kb_service),
):
    """确认知识库文件选择，创建一张可供后续加工节点使用的输入表。"""
    with _map_input_errors():
        return await svc.confirm(
            user, workspace_id, body.kb_id, body.folder_id, body.document_ids,
            body.title, body.idempotency_key,
        )


@router.post("/{workspace_id}/input-tables/{table_id}/process")
async def process_table(workspace_id: str, table_id: str, body: ProcessTable,
                        user=Depends(current_user), svc=Depends(get_workspace_excel_service)):
    """试跑或保存加工结果；所有行在后端加工，历史输入和结果保持可回看。"""
    with _map_input_errors():
        return await svc.process(user, workspace_id, table_id, body.operator, body.config,
                                 body.title.strip(), body.idempotency_key, body.preview)


@router.post("/{workspace_id}/input-tables/{table_id}/rerun")
async def rerun_chain(workspace_id: str, table_id: str, body: RerunChain,
                      user=Depends(current_user), svc=Depends(get_workspace_excel_service)):
    """从原始输入快照重跑选中结果的加工链，保留旧结果并返回新末端结果。"""
    with _map_input_errors():
        return await svc.rerun(user, workspace_id, table_id, body.idempotency_key)


@router.post("/{workspace_id}/input-tables/{table_id}/deliver")
async def deliver_result(workspace_id: str, table_id: str, body: DeliverResult,
                         user=Depends(current_user), svc=Depends(get_workspace_delivery_service)):
    """预检或首次创建私有表格草稿；同一快照重复提交返回已绑定制品，永不发布或覆盖。"""
    with _map_input_errors():
        return await svc.deliver(user, workspace_id, table_id, body.title, body.preview)


@router.get("/{workspace_id}/steps")
async def list_steps(workspace_id: str, user=Depends(current_user), svc=Depends(get_workspace_steps_service)):
    """列出步骤，动态比较配置版本及上游结果，返回待更新状态。"""
    with _map_input_errors():
        return await svc.list(user, workspace_id)


@router.post("/{workspace_id}/steps", status_code=201)
async def create_step(workspace_id: str, body: StepConfig, user=Depends(current_user), svc=Depends(get_workspace_steps_service)):
    """保存新步骤及其唯一输入；配置保存后可独立试跑或执行。"""
    with _map_input_errors():
        return await svc.save(user, workspace_id, body.model_dump())


@router.patch("/{workspace_id}/steps/{step_id}")
async def update_step(workspace_id: str, step_id: str, body: StepConfig, user=Depends(current_user), svc=Depends(get_workspace_steps_service)):
    """按版本更新配置，保留上次结果；后续步骤自动显示待更新。"""
    with _map_input_errors():
        return await svc.save(user, workspace_id, body.model_dump(), step_id)


@router.get("/{workspace_id}/steps/{step_id}/runs")
async def step_runs(workspace_id: str, step_id: str, user=Depends(current_user), svc=Depends(get_workspace_steps_service)):
    """读取最近 100 次成功或失败记录，结果表可通过快照接口只读查看。"""
    with _map_input_errors():
        return await svc.history(user, workspace_id, step_id)


@router.post("/{workspace_id}/steps/{step_id}/execute")
async def execute_step(workspace_id: str, step_id: str, preview: bool = False, user=Depends(current_user), svc=Depends(get_workspace_steps_service), executions=Depends(get_workspace_executions_service)):
    """试跑即时返回；正式执行转入后台队列，返回 execution_id 供查询。"""
    with _map_input_errors():
        if preview:
            return await svc.execute(user, workspace_id, step_id, True)
        from uuid import uuid4
        return await executions.submit(user, workspace_id, step_id, str(uuid4()))


class ExecutionRequest(BaseModel):
    step_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=1, max_length=128)
    mode: Literal['update', 'rerun'] = 'update'


class ReviewRequest(BaseModel):
    issue_key: str = Field(min_length=1, max_length=128)
    action: Literal['ignored', 'resolved', 'reopened']
    note: str = Field(min_length=1, max_length=2000)
    key_fields: list[str] = Field(default_factory=list, max_length=20)


@router.get('/{workspace_id}/input-tables/{table_id}/issues')
async def table_issues(workspace_id: str, table_id: str, key_fields: Annotated[list[str] | None, Query()] = None,
                       offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200),
                       user=Depends(current_user), svc=Depends(get_workspace_reviews_service)):
    """检查整张表的空缺、重复、业务键冲突及加工失败，分页返回问题和审阅记录。"""
    with _map_input_errors():
        return await svc.inspect(user, workspace_id, table_id, key_fields, offset, limit)


@router.get('/{workspace_id}/input-tables/{table_id}/rows/{source_row}/lineage')
async def row_lineage(workspace_id: str, table_id: str, source_row: int,
                      user=Depends(current_user), svc=Depends(get_workspace_reviews_service)):
    """核验原文权限后追溯该行两侧输入、原文件、AI 依据和人工修改记录。"""
    with _map_input_errors():
        return await svc.lineage(user, workspace_id, table_id, source_row)


@router.post('/{workspace_id}/input-tables/{table_id}/reviews', status_code=201)
async def review_issue(workspace_id: str, table_id: str, body: ReviewRequest,
                       user=Depends(current_user), svc=Depends(get_workspace_reviews_service)):
    """追加问题核对记录；标记已核对不会更改表格值，旧记录始终保留。"""
    with _map_input_errors():
        return await svc.review(user, workspace_id, table_id, body.model_dump())


@router.post('/{workspace_id}/executions', status_code=202)
async def submit_execution(workspace_id: str, body: ExecutionRequest, user=Depends(current_user), svc=Depends(get_workspace_executions_service)):
    """冻结本轮配置并排队；update 复用有效结果，rerun 重做整条依赖链。"""
    with _map_input_errors():
        return await svc.submit(user, workspace_id, body.step_id, body.idempotency_key, body.mode)


@router.get('/{workspace_id}/executions')
async def list_executions(workspace_id: str, user=Depends(current_user), svc=Depends(get_workspace_executions_service)):
    """只读最近 100 轮执行、进度和错误；刷新页面不会重新执行算子。"""
    with _map_input_errors():
        return await svc.list_executions(user, workspace_id)


@router.post('/{workspace_id}/executions/{execution_id}/{action}')
async def control_execution(workspace_id: str, execution_id: str, action: Literal['cancel', 'retry'], user=Depends(current_user), svc=Depends(get_workspace_executions_service)):
    """取消在批次或步骤边界生效；重试沿用本轮配置，跳过已经保存的进度。"""
    with _map_input_errors():
        return await svc.control(user, workspace_id, execution_id, action)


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
