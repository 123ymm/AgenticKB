"""PostgreSQL schema initialization for Mining v3.0.

Ensures the target database exists (creates if needed),
then applies DDL for both asset_core and mining_runtime tables.
"""
from __future__ import annotations

import logging
from pathlib import Path

import psycopg

from knowledge_mining.mining.maintenance.database_upgrade.contract import (
    CURRENT_SCHEMA_CHECKSUM,
    CURRENT_SCHEMA_VERSION,
    MIGRATION_LEDGER_TABLE,
    SCHEMA_MARKER_ID,
)

from .pg_config import MiningDbConfig

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ASSET_DDL = _REPO_ROOT / "databases" / "asset_core" / "schemas" / "002_asset_core_postgresql.sql"
_RUNTIME_DDL = _REPO_ROOT / "databases" / "mining_runtime" / "schemas" / "002_mining_runtime_postgresql.sql"
_RUNTIME_DDL_V3 = _REPO_ROOT / "databases" / "mining_runtime" / "schemas" / "003_mining_runtime_domain.sql"
_RUNTIME_DDL_V4 = _REPO_ROOT / "databases" / "mining_runtime" / "schemas" / "004_mining_runtime_run_stage.sql"
_RUNTIME_DDL_V5 = _REPO_ROOT / "databases" / "mining_runtime" / "schemas" / "005_mining_workflow_runtime.sql"
_RUNTIME_DDL_V6 = _REPO_ROOT / "databases" / "mining_runtime" / "schemas" / "006_mining_run_preflight.sql"
_ASSET_DOMAIN_DDL = _REPO_ROOT / "databases" / "asset_core" / "schemas" / "003_asset_core_domain_isolation.sql"
_ASSET_WORKFLOW_DDL = _REPO_ROOT / "databases" / "asset_core" / "schemas" / "004_asset_snapshot_workflow_binding.sql"
# KB management — kb 三表 + asset_documents 004 ALTER。
# 004_kb_isolation 引用 knowledge_bases（FK），必须在 kb 三表之后；且引用 asset_documents，
# 必须在 002_asset_core 之后。
_KB_USERS_DDL = _REPO_ROOT / "databases" / "kb" / "schemas" / "001_kb_users.sql"
# Phase 2 鉴权：ALTER kb_users 加 password_hash + site_role。必须紧跟 001（ALTER 依赖基表已建）。
_KB_USERS_AUTH_DDL = _REPO_ROOT / "databases" / "kb" / "schemas" / "006_kb_users_auth.sql"
_KB_BASES_DDL = _REPO_ROOT / "databases" / "kb" / "schemas" / "002_knowledge_bases.sql"
# 收口 visibility 为 private/public(ALTER knowledge_bases 的 CHECK,必须紧跟 002 之后)。
_KB_VISIBILITY_DDL = _REPO_ROOT / "databases" / "kb" / "schemas" / "007_kb_visibility_narrow.sql"
_KB_MEMBERS_DDL = _REPO_ROOT / "databases" / "kb" / "schemas" / "003_kb_members.sql"
_KB_FOLDERS_DDL = _REPO_ROOT / "databases" / "kb" / "schemas" / "004_kb_folders.sql"
_KB_ISOLATION_DDL = _REPO_ROOT / "databases" / "asset_core" / "schemas" / "004_kb_isolation.sql"
_KB_FILE_META_DDL = _REPO_ROOT / "databases" / "asset_core" / "schemas" / "005_kb_file_meta.sql"
# KB 中心化挖掘（P2'）：kb 范式绑定 + build/run 的 kb_id 归属列。
_KB_MINING_BINDING_DDL = _REPO_ROOT / "databases" / "kb" / "schemas" / "005_kb_mining_binding.sql"
_ASSET_BUILD_KB_DDL = _REPO_ROOT / "databases" / "asset_core" / "schemas" / "006_asset_build_kb.sql"
_ASSET_BLOCK_TYPE_IMAGE_DDL = _REPO_ROOT / "databases" / "asset_core" / "schemas" / "007_asset_block_type_image.sql"
_MINING_RUN_KB_DDL = _REPO_ROOT / "databases" / "mining_runtime" / "schemas" / "007_mining_run_kb.sql"
_MINING_RUN_LEASE_DDL = _REPO_ROOT / "databases" / "mining_runtime" / "schemas" / "008_mining_run_leases.sql"
_MINING_RUN_KB_QUEUE_DDL = (
    _REPO_ROOT / "databases" / "mining_runtime" / "schemas" / "009_mining_run_kb_queue.sql"
)
# 同库排队（MCP 上传自动触发）：queued 不占唯一性槽位，仅活跃状态互斥。
_MINING_RUN_KB_AUTO_QUEUE_DDL = (
    _REPO_ROOT / "databases" / "mining_runtime" / "schemas" / "010_mining_run_kb_auto_queue.sql"
)
# M1 对象存储地基（WP0.4/WP1A）：storage objects / upload sessions / quotas /
# outbox + asset_documents/snapshots/snapshot_links 扩展。纯增量幂等（ADR-0003 D-004）。
_OBJECT_STORAGE_DDL = (
    _REPO_ROOT / "databases" / "asset_core" / "schemas" / "008_object_storage_foundation_postgresql.sql"
)
# M2 影子解析运行投影（Shadow Parse）：asset_parse_runs 一张表，纯增量幂等。
# 依赖 008（parse_ir_storage_object_id 指向 asset_storage_objects），必须挂在其后。
_SHADOW_PARSE_DDL = (
    _REPO_ROOT / "databases" / "asset_core" / "schemas" / "009_shadow_parse_runs_postgresql.sql"
)
# M4 Parse Run 完整状态机（含 SUPERSEDED）+ attempt 事件表；依赖 009。
_M4_PARSE_RUN_STATE_DDL = (
    _REPO_ROOT / "databases" / "asset_core" / "schemas" / "010_m4_parse_run_state_machine_postgresql.sql"
)
# M5 切片编译落库：asset_raw_segments 增列 + element links 表；依赖 001。
_M5_SEGMENT_LINKS_DDL = (
    _REPO_ROOT / "databases" / "asset_core" / "schemas" / "011_m5_segment_links_postgresql.sql"
)
# 切片编译器 v2 语义角色词表（definition/enumeration/...）：存量库约束加宽，
# 幂等 DROP+ADD（同 007 block_type 模式）。
_SEMANTIC_ROLE_V2_DDL = (
    _REPO_ROOT / "databases" / "asset_core" / "schemas" / "012_semantic_role_v2.sql"
)
# Retrieval v2/final+staging schema.  This must run before workers start;
# repositories are forbidden from issuing DDL on document-processing paths.
_RETRIEVAL_ASSETS_V2_DDL = (
    _REPO_ROOT
    / "databases"
    / "asset_core"
    / "schemas"
    / "013_retrieval_assets_v2_staging.sql"
)
# A1 来源记录面（37/38 号）：证据精确定位双表 + 可解析率审计视图。启动
# 迁移，紧跟 013（locator 晋升清单挂在 PROMOTE_TABLE_COLUMNS 上）。
_SOURCE_LOCATORS_DDL = (
    _REPO_ROOT
    / "databases"
    / "asset_core"
    / "schemas"
    / "014_a1_source_locators.sql"
)
# A2/A3（39 号）：units.section_ref（范围下推键）+ nodes.element_id（大纲桥）
# + table cells 类型化事实 + structured_assets.sheet_name。幂等 ALTER，
# 存量行为 NULL；历史补齐走专用重放 CLI。
_SECTION_SCOPE_TYPED_CELLS_DDL = (
    _REPO_ROOT
    / "databases"
    / "asset_core"
    / "schemas"
    / "015_a2a3_section_scope_typed_cells.sql"
)
# 库级默认检索范式（008_mcp_access / 010_mcp_access_config 已于批次3 退役：
# 数据面删除走 databases/migrations 版本化迁移与部署门禁）。
_KB_DEFAULT_PARADIGM_DDL = (
    _REPO_ROOT / "databases" / "kb" / "schemas" / "009_kb_default_paradigm.sql"
)
_KB_LIFECYCLE_DDL = (
    _REPO_ROOT
    / "databases"
    / "kb"
    / "schemas"
    / "011_kb_lifecycle_names_and_default_workflow.sql"
)
# 一张网接入（47 号，审查 H4）：导入登记面 + KB 引用表。012 依赖 knowledge_bases；
# 016 自包含。Java 检索 mapper 无条件引用 kb_document_refs——必须进启动链，
# 否则新环境/reset 后所有 KB 检索报 relation does not exist。
_ONENET_IMPORTS_DDL = (
    _REPO_ROOT / "databases" / "asset_core" / "schemas" / "016_onenet_imports.sql"
)
_KB_DOCUMENT_REFS_DDL = (
    _REPO_ROOT / "databases" / "kb" / "schemas" / "012_kb_document_refs.sql"
)
# 快照废弃轨道（017）：deprecated_at + lifecycle 索引——GC（7 天回收）判定列。
_SNAPSHOT_DEPRECATION_DDL = (
    _REPO_ROOT / "databases" / "asset_core" / "schemas" / "017_snapshot_deprecation.sql"
)
# 51号批次1：用户↔domain 绑定表（public 可见性/建库权限依赖）。
_USER_DOMAINS_DDL = (
    _REPO_ROOT / "databases" / "kb" / "schemas" / "013_user_domains.sql"
)
# 51号批次2：MCP 多钥匙化——一人多把单域钥匙 + 钥匙级开放库。
_MCP_KEYS_DDL = _REPO_ROOT / "databases" / "kb" / "schemas" / "014_mcp_keys.sql"
# Unified Web/API/MCP access ledger. It belongs to the converged schema rather
# than to a single runtime service.
_KNOWLEDGE_ACCESS_RECORDS_DDL = (
    _REPO_ROOT / "databases" / "kb" / "schemas" / "015_knowledge_access_records.sql"
)
_KNOWLEDGE_ACCESS_RECORD_PAYLOADS_DDL = (
    _REPO_ROOT
    / "databases"
    / "kb"
    / "schemas"
    / "016_knowledge_access_record_payloads.sql"
)
# 61号表格知识制品 MVP：制品六张表（自包含、身份列无 FK，挂链尾即可；
# 存量库同文版本化迁移=core/20261016_007_kb_artifacts）。
_KB_ARTIFACTS_DDL = (
    _REPO_ROOT
    / "databases"
    / "kb"
    / "schemas"
    / "017_kb_artifacts.sql"
)
# 63号批次1：wiki 制品底座——来源绑定 + wiki 三表 + 检索单元 HNSW（自包含、
# 身份列无 FK；batches 通道通用化折在 017；存量库同文版本化迁移
# =core/20261021_010_wiki_artifacts；vector 扩展由链首 002_asset_core 保证）。
_WIKI_ARTIFACTS_DDL = (
    _REPO_ROOT
    / "databases"
    / "kb"
    / "schemas"
    / "018_wiki_artifacts.sql"
)
# 66号批次1：wiki 目录草稿持久化——kb_wiki_tocs 单表（自包含、身份列无 FK；
# 存量库同文版本化迁移=core/20261103_011_wiki_toc）。
_WIKI_TOC_DDL = (
    _REPO_ROOT
    / "databases"
    / "kb"
    / "schemas"
    / "019_wiki_toc.sql"
)
# KB 硬删任务化（013）：status 加 deleting + kb_purge_tasks 进度表。
_KB_PURGE_TASKS_DDL = (
    _REPO_ROOT / "databases" / "kb" / "schemas" / "013_kb_purge_tasks.sql"
)
# KB 整库导出任务（020，原 018：与上游 wiki 的 018 撞号让位改号）：打包下载
# 通道的任务进度表（自包含，链尾安全；存量库同文版本化迁移
# =core/20261026_010_kb_export_tasks）。
_KB_EXPORT_TASKS_DDL = (
    _REPO_ROOT / "databases" / "kb" / "schemas" / "020_kb_export_tasks.sql"
)
# 67号工作台 MVP：工作台 7 表（登记/成员/来源/运行/输出/绑定/导出）。自包含——
# kb_workspace_* 之间的 FK 组内自洽，无跨表引用，挂链尾；存量库同文版本化迁移
# =core/20261116_012_kb_workspaces。
_KB_WORKSPACES_DDL = (
    _REPO_ROOT / "databases" / "kb" / "schemas" / "021_kb_workspaces.sql"
)
# 图片VLM图注方案B：图注缓存表（自包含、无 FK，挂链尾；存量库同文版本化迁移
# =core/20261124_013_asset_figure_caption_cache）。
_FIGCAP_CACHE_DDL = (
    _REPO_ROOT
    / "databases"
    / "asset_core"
    / "schemas"
    / "018_asset_figure_caption_cache.sql"
)
# S1 文件格式支持补全：快照 MIME 白名单放宽（旧二进制 Office xls/ppt 直存；
# 纯放宽 DROP+ADD，存量零变更；存量库同文版本化迁移
# =core/20261125_014_legacy_office_mime_snapshot）。
_LEGACY_OFFICE_MIME_DDL = (
    _REPO_ROOT
    / "databases"
    / "asset_core"
    / "schemas"
    / "019_legacy_office_mime_snapshot.sql"
)
# S2 文件格式支持补全：快照 MIME 白名单放宽（csv/json 直存；纯放宽幂等；
# 存量库同文版本化迁移=core/20261125_015_csv_json_mime_snapshot）。
_CSV_JSON_MIME_DDL = (
    _REPO_ROOT
    / "databases"
    / "asset_core"
    / "schemas"
    / "020_csv_json_mime_snapshot.sql"
)
# S3 文件格式支持补全：快照 MIME 白名单放宽（独立图片 png/jpeg 入库；
# 纯放宽幂等；存量库同文版本化迁移=core/20261125_016_image_mime_snapshot）。
_IMAGE_MIME_DDL = (
    _REPO_ROOT
    / "databases"
    / "asset_core"
    / "schemas"
    / "021_image_mime_snapshot.sql"
)
# PR#16 Wiki 升级：自定义页型草稿 Schema + 编译页表（kb 域 schemas 独立
# 编号 022/023；存量库同文版本化迁移=core/20261128_017/20261202_018，
# 合并时由 013/014 重编号避开 asset_core 侧 013~016）。
_KB_WIKI_DRAFT_SCHEMAS_DDL = (
    _REPO_ROOT / "databases" / "kb" / "schemas" / "022_kb_wiki_draft_schemas.sql"
)
_KB_WIKI_COMPILE_PAGES_DDL = (
    _REPO_ROOT / "databases" / "kb" / "schemas" / "023_kb_wiki_compile_pages.sql"
)
_WORKFLOW_CONTROL_DDL = _REPO_ROOT / "databases" / "mining_control" / "schemas" / "001_mining_workflow_postgresql.sql"


def _connect_safely(
    cfg: MiningDbConfig,
    *,
    maintenance: bool,
    autocommit: bool,
):
    """Open PostgreSQL without propagating credential-bearing driver errors."""
    database_name = "postgres" if maintenance else cfg.pg_dbname
    conninfo = cfg.maintenance_conninfo if maintenance else cfg.conninfo
    try:
        return psycopg.connect(
            conninfo,
            autocommit=autocommit,
            connect_timeout=5,
        )
    except psycopg.Error:
        # psycopg connection errors may echo the full conninfo (including the
        # password). Suppress the driver context at this boundary.
        raise RuntimeError(
            f"Unable to connect to PostgreSQL database {database_name!r}"
        ) from None


def ensure_database(cfg: MiningDbConfig) -> None:
    """Create the target database if it doesn't exist (connects to postgres maintenance DB)."""
    from psycopg import sql

    conn = _connect_safely(
        cfg,
        maintenance=True,
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (cfg.pg_dbname,))
            if cur.fetchone() is None:
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cfg.pg_dbname)))
                logger.info("Created database %s", cfg.pg_dbname)
            else:
                logger.info("Database %s already exists", cfg.pg_dbname)
    finally:
        conn.close()


def domain_schema_paths() -> tuple[Path, ...]:
    """Return asset/runtime DDLs that are safe for every Domain database."""
    return (
        _ASSET_DDL,
        # KB management — kb 三表 + folders（FK→knowledge_bases）+ asset_documents ALTER。
        # kb_isolation 引用 knowledge_bases 与 asset_documents，必须在这两者之后。
        _KB_USERS_DDL,
        _KB_USERS_AUTH_DDL,  # Phase 2 鉴权列（ALTER kb_users，紧跟 001）
        _KB_BASES_DDL,
        _KB_VISIBILITY_DDL,  # 收口 visibility CHECK(private/public),紧跟 002
        _KB_MEMBERS_DDL,
        _KB_FOLDERS_DDL,
        _KB_ISOLATION_DDL,
        _KB_FILE_META_DDL,
        _RUNTIME_DDL,
        _RUNTIME_DDL_V3,
        _RUNTIME_DDL_V4,
        _RUNTIME_DDL_V5,
        _RUNTIME_DDL_V6,
        _ASSET_DOMAIN_DDL,
        _ASSET_WORKFLOW_DDL,
        # KB 中心化挖掘（P2'）：放最后，确保引用的基表（knowledge_bases / asset_builds / mining_runs）都已建。
        _KB_MINING_BINDING_DDL,
        _ASSET_BUILD_KB_DDL,
        _ASSET_BLOCK_TYPE_IMAGE_DDL,
        _MINING_RUN_KB_DDL,
        _MINING_RUN_LEASE_DDL,
        _MINING_RUN_KB_QUEUE_DDL,
        _MINING_RUN_KB_AUTO_QUEUE_DDL,
        # M1 对象存储地基：依赖 asset_documents / asset_document_snapshots（链内已建）。
        _OBJECT_STORAGE_DDL,
        # M2 影子解析投影：依赖 008 的 asset_storage_objects（parse_ir 对象注册），挂链尾。
        _SHADOW_PARSE_DDL,
        # M4 状态机扩列 + attempt 事件：依赖 009 的 asset_parse_runs。
        _M4_PARSE_RUN_STATE_DDL,
        # M5 切片落库：asset_raw_segments 增列 + links 表。
        _M5_SEGMENT_LINKS_DDL,
        # v2 语义角色词表加宽（存量库幂等迁移）。
        _SEMANTIC_ROLE_V2_DDL,
        # Retrieval v2/final+staging：启动迁移，严禁业务 repository 热路径 DDL。
        _RETRIEVAL_ASSETS_V2_DDL,
        # A1 来源记录面：依赖 013 的 units 表语义（仅审计视图口径，无 FK）。
        _SOURCE_LOCATORS_DDL,
        # A2/A3：013 表的幂等 ALTER（依赖 units/nodes/cells 表已存在）。
        _SECTION_SCOPE_TYPED_CELLS_DDL,
        # 库级默认检索范式（依赖 knowledge_bases，链尾安全）。
        _KB_DEFAULT_PARADIGM_DDL,
        # Active KB names are owner-scoped; migrate the retired default workflow.
        _KB_LIFECYCLE_DDL,
        # 一张网接入（链尾：016 自包含；012 仅依赖 knowledge_bases）。
        _ONENET_IMPORTS_DDL,
        _KB_DOCUMENT_REFS_DDL,
        _SNAPSHOT_DEPRECATION_DDL,
        _KB_PURGE_TASKS_DDL,
        # 51号批次1：用户↔域绑定（public 可见性/建库权限依赖）。
        _USER_DOMAINS_DDL,
        # 51号批次2：MCP 多钥匙（依赖 kb_users/knowledge_bases，链尾安全）。
        _MCP_KEYS_DDL,
        _KNOWLEDGE_ACCESS_RECORDS_DDL,
        _KNOWLEDGE_ACCESS_RECORD_PAYLOADS_DDL,
        # 61号表格知识制品：六张自包含表，紧跟 016（链尾）。
        _KB_ARTIFACTS_DDL,
        # 63号批次1：wiki 制品底座四表（自包含，挂链尾；HNSW 依赖 vector 扩展，
        # 链首 002_asset_core 已 CREATE EXTENSION IF NOT EXISTS vector）。
        _WIKI_ARTIFACTS_DDL,
        # 66号批次1：wiki 目录草稿表（自包含，挂链尾）。
        _WIKI_TOC_DDL,
        # KB 整库导出任务表（020，原 018：与 wiki 的 018 撞号让位改号——启动链
        # 无 ledger、按文件名无记账，改号安全；存量库迁移 id 不变）：自包含，链尾。
        _KB_EXPORT_TASKS_DDL,
        # 67号工作台 MVP：kb_workspace_* 七表（自包含，挂链尾）。
        _KB_WORKSPACES_DDL,
        # 图片VLM图注方案B：asset_figure_caption_cache（自包含，挂链尾）。
        _FIGCAP_CACHE_DDL,
        # S1 文件格式支持补全：快照 MIME 白名单放宽（挂链尾，纯放宽幂等）。
        _LEGACY_OFFICE_MIME_DDL,
        # S2 文件格式支持补全：快照 MIME 白名单放宽（csv/json，挂链尾）。
        _CSV_JSON_MIME_DDL,
        # S3 文件格式支持补全：快照 MIME 白名单放宽（image png/jpeg，挂链尾）。
        _IMAGE_MIME_DDL,
        # PR#16 Wiki 升级：自定义页型草稿 Schema + 编译页表（挂链尾）。
        _KB_WIKI_DRAFT_SCHEMAS_DDL,
        _KB_WIKI_COMPILE_PAGES_DDL,
    )


def primary_schema_paths() -> tuple[Path, ...]:
    """Return primary DB DDLs, including the global Workflow control store."""
    return (*domain_schema_paths(), _WORKFLOW_CONTROL_DDL)


def _ensure_schema_paths(cfg: MiningDbConfig, ddl_paths: tuple[Path, ...]) -> None:
    ensure_database(cfg)

    conn = _connect_safely(
        cfg,
        maintenance=False,
        autocommit=True,
    )
    try:
        for ddl_path in ddl_paths:
            ddl = ddl_path.read_text(encoding="utf-8")
            _execute_ddl(
                conn,
                ddl,
                transactional=ddl_path
                in (
                    _RUNTIME_DDL_V4,
                    _RUNTIME_DDL_V5,
                    _RUNTIME_DDL_V6,
                    _ASSET_DOMAIN_DDL,
                    _ASSET_WORKFLOW_DDL,
                    _KB_ISOLATION_DDL,
                    _KB_MINING_BINDING_DDL,
                    _ASSET_BUILD_KB_DDL,
                    _MINING_RUN_KB_DDL,
                    _MINING_RUN_KB_QUEUE_DDL,
                    _MINING_RUN_KB_AUTO_QUEUE_DDL,
                    _RETRIEVAL_ASSETS_V2_DDL,
                    _KB_LIFECYCLE_DDL,
                ),
            )
            logger.info("Applied DDL: %s", ddl_path.name)
    finally:
        conn.close()


def ensure_primary_schema(cfg: MiningDbConfig) -> None:
    """Initialize the primary database, including global Workflow control tables."""
    _ensure_schema_paths(cfg, primary_schema_paths())


def ensure_domain_schema(cfg: MiningDbConfig) -> None:
    """Initialize one Domain database without global Workflow control tables."""
    _ensure_schema_paths(cfg, domain_schema_paths())


def ensure_schema(cfg: MiningDbConfig) -> None:
    """Backward-compatible primary schema initializer."""
    ensure_primary_schema(cfg)


def assert_schema_contract(cfg: MiningDbConfig) -> None:
    """Read-only production startup guard for the versioned migration ledger."""

    conn = _connect_safely(cfg, maintenance=False, autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT to_regclass(%s) IS NOT NULL",
                (f"public.{MIGRATION_LEDGER_TABLE}",),
            )
            ledger_row = cur.fetchone()
            if not ledger_row or not ledger_row[0]:
                raise RuntimeError(
                    "database migration required: migration ledger is missing; "
                    "run deploy-sync.sh apply before starting mining"
                )
            cur.execute(
                f"""SELECT EXISTS (
                        SELECT 1 FROM {MIGRATION_LEDGER_TABLE}
                         WHERE migration_id = %s AND checksum = %s
                           AND details_json->>'schema_version' = %s
                     )""",
                (SCHEMA_MARKER_ID, CURRENT_SCHEMA_CHECKSUM, CURRENT_SCHEMA_VERSION),
            )
            version_row = cur.fetchone()
            if not version_row or not version_row[0]:
                raise RuntimeError(
                    f"database migration required: expected schema {CURRENT_SCHEMA_VERSION}"
                )
    finally:
        conn.close()


def _execute_ddl(conn, ddl: str, *, transactional: bool = False) -> None:
    """Execute DDL statement-by-statement, ignoring duplicate object errors.

    Splits on semicolons but respects dollar-quoted strings ($$...$$)
    used in PL/pgSQL function bodies.
    """
    import psycopg.errors

    stmts = _split_ddl(ddl)
    if transactional:
        with conn.transaction():
            for stmt in stmts:
                stmt = _strip_leading_comments(stmt)
                if not stmt:
                    continue
                try:
                    with conn.cursor() as cur:
                        cur.execute(stmt)
                except Exception as exc:
                    logger.error("DDL execution failed: %s | Statement: %s", exc, stmt[:200])
                    raise
        return

    for stmt in stmts:
        stmt = _strip_leading_comments(stmt)
        if not stmt:
            continue
        try:
            with conn.cursor() as cur:
                cur.execute(stmt)
        except (
            psycopg.errors.DuplicateObject,
            psycopg.errors.DuplicateTable,
            psycopg.errors.DuplicateFunction,
        ):
            pass  # Already exists — idempotent
        except Exception as exc:
            logger.error("DDL execution failed: %s | Statement: %s", exc, stmt[:200])
            raise


def _strip_leading_comments(stmt: str) -> str:
    """Remove leading single-line comments (-- ...) from a SQL statement."""
    lines = stmt.split("\n")
    start = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("--") or not stripped:
            start = i + 1
        else:
            break
    result = "\n".join(lines[start:]).strip()
    return result


def _split_ddl(ddl: str) -> list[str]:
    """Split DDL on semicolons, respecting $$ quoting and line comments."""
    stmts: list[str] = []
    current: list[str] = []
    in_dollar_quote = False
    in_line_comment = False

    i = 0
    while i < len(ddl):
        if in_line_comment:
            current.append(ddl[i])
            if ddl[i] == "\n":
                in_line_comment = False
            i += 1
        elif ddl[i:i+2] == "--" and not in_dollar_quote:
            in_line_comment = True
            current.append("--")
            i += 2
        elif ddl[i:i+2] == "$$" and not in_dollar_quote:
            in_dollar_quote = True
            current.append("$$")
            i += 2
        elif ddl[i:i+2] == "$$" and in_dollar_quote:
            in_dollar_quote = False
            current.append("$$")
            i += 2
        elif ddl[i] == ";" and not in_dollar_quote:
            current.append(";")
            stmt = "".join(current).strip()
            if stmt:
                stmts.append(stmt)
            current = []
            i += 1
        else:
            current.append(ddl[i])
            i += 1

    # Handle remaining text
    remaining = "".join(current).strip()
    if remaining:
        stmts.append(remaining)

    return stmts
