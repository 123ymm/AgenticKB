"""Wiki 制品编译管线主体（63号 §四 / 批次3 Task 3）—— CompileService。

六步管线的 ②③④⑤⑥ 落点（①绑定在 WikiService.sources）：

    start → [取材、指纹落库、聚类] → awaiting_clusters
    generate-toc → [冻结页型和参数，按簇生成目录] → awaiting_toc
    confirm_toc → [按冻结的批大小和逐页素材映射写作
        → 每批后全量链接重算 → 页级引用校验（确定性）
        → 质量 LLM 一次 → 矛盾/待解/术语专页 → completed]

关键口径（批次3 决策1-7）：
- **状态机入 batches.details**（增量合并写 + state 守卫——cancel 抢先不被
  覆写）；row_count 在 completed 时原子落页数。
- **generation_client 是 GenerationClient 协议形态的同步阻塞客户端**
  （生产=LLMServiceAsyncGenerationClient，任务通道+退避重试）；每次调用包
  ``await asyncio.to_thread``（同批次2 embedding 口径——DB 调用留主 loop）。
- **幂等键即重跑稳定器**（决策4）：``_generation_key(kind, prompt_version,
  expected_output_type, payload)`` 四参——prompt 版本冻结在
  wiki_compile_prompts（升级 prompt 必须升版本，详见该模块 docstring）。
- 树形目录确认使用批次和候选令牌，已匹配的同键页复用原正文。新增机器页
  使用仅插入写入，保护并发创建的页面。旧目录确认沿用原写作接口。
- 候选树、来源指纹、聚类成员和有效参数存入批次详情。调参重跑保留旧批次，
  复用前核对来源范围、指纹和聚类参数。
- **validate_pages_for_publish（决策7）** 在 wiki_compile_pages（本模块
  转出，WikiLifecycle.publish 复用；表格 publish 路径不受影响）。

候选目录处理见 wiki_compile_toc，提示词见 wiki_compile_prompts，
来源链接和专页写入见 wiki_compile_pages。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass, replace
from typing import Any

from knowledge_mining.mining.kb.db_wiki import WikiError, compute_page_edges, normalize_page_key
from knowledge_mining.mining.kb.db_compile_inputs import ACTIVE_COMPILE_STATES
from knowledge_mining.mining.kb.db_wiki_rebuild import rebuild_base
from knowledge_mining.mining.kb.db_wiki_toc import compiled_tree, derive_compile_toc
from knowledge_mining.mining.kb.services.artifact_service import (
    ROLE_DESIGN,
    _check_freshness,
    _expected_dt,
)
from knowledge_mining.mining.kb.services.wiki_compile_pages import (
    PageStager,
    blockquote_of,
    constraint_text,
    expand_toc_pages,
    extract_src_refs,
    group_provenance,
    normalize_toc,
    page_flags,
    tags_from_label,
    toc_digest_text,
    toc_page_count,
    toc_validation_error,
    validate_pages_for_publish,
    write_derived_pages,
    write_machine_page,
)
from knowledge_mining.mining.kb.services.wiki_compile_toc import (
    SPECIAL_TYPES, allocate_keys, expand_candidate, match_existing, model_candidate,
    validate_candidate,
)
from knowledge_mining.mining.kb.wiki_toc import legacy_sections, walk_pages
from knowledge_mining.mining.kb.services.wiki_compile_prompts import (
    MAX_PAGES,
    PAGE_PROMPT_VERSION,
    PAGE_JSON_OUTPUT,
    PAGE_SYSTEM_HEAD,
    QUALITY_PROMPT_VERSION,
    QUALITY_SYSTEM,
    TOC_PROMPT_VERSION,
    TOC_RETRY_NOTE,
    TOC_SYSTEM,
)
from knowledge_mining.mining.kb.wiki_clustering import (
    Cluster,
    build_cluster_context,
    cluster_units,
)
from knowledge_mining.mining.kb.wiki_schema import legacy_wiki_schema, wiki_page_types
from knowledge_mining.mining.kb.wiki_validation import wiki_page_targets
from knowledge_mining.mining.kb.wiki_markdown import annotate_legacy_wiki_body
from knowledge_mining.mining.kb.wiki_compile_config import (
    CLUSTER_ALGORITHM_VERSION, MAX_UNITS, PAGE_INPUT_CHARS, UNIT_INPUT_CHARS,
    compile_config, earliest_stage, source_scopes,
)
from knowledge_mining.mining.retrieval_projection.llm_generation import (
    _generation_key,
)

logger = logging.getLogger(__name__)

__all__ = [
    "CompileService", "validate_pages_for_publish", "drop_prepare_cache",
    "TOC_PROMPT_VERSION", "PAGE_PROMPT_VERSION", "QUALITY_PROMPT_VERSION",
    "MAX_PAGES", "MAX_UNITS",
]

#: 取材量级护栏（决策2：Σ scope 单元 > 30000 → 422，防 40 万向量库 OOM）。
#: 写作批大小（63号 §4.6：25 页/批批间约束注入）。
PAGES_PER_BATCH = 25
#: 目录 LLM 输入取按成员数 top 簇数（决策3：输入有界）。
TOC_TOP_CLUSTERS = 150
#: 专页数量上限在 wiki_compile_pages（GLOSSARY_CAP/OPEN_QUESTION_CAP——模板
#: 生成与上限同域）。
#: 正文零合法引用时 provenance 回退簇成员数（决策6：取材完整）。
PROVENANCE_FALLBACK_IDS = 8
#: 簇代表句截断（目录 LLM 输入）与目录 top 目录数。
_REPRESENTATIVE_CHARS = 120
_TOP_DIRS = 3

#: 在飞状态集（start 守卫 / cancel 前置共用）。
_INFLIGHT_STATES = ACTIVE_COMPILE_STATES

_PREPARED_FIELDS = ("cluster_summary", "clusters_digest", "stats", "source_fingerprint",
                    "prepared_scopes", "prepared_fingerprint", "prepared_batch_id", "prepared_source_order")
_CANDIDATE_FIELDS = ("toc", "toc_candidate", "toc_page_types", "toc_type_labels",
                     "toc_page_definitions", "toc_clusters", "glossary", "open_questions")

#: 后台编译任务强引用集（事件循环对 Task 只持弱引用——照批次2 _EMBED_TASKS /
#: onenet._bg_tasks 模式；done 回调释放）。在飞防重入由守卫事务权威承担
#: （审查 Minor：原 in-flight 键集合只写不读，死状态已删）。
_COMPILE_TASKS: set["asyncio.Task[None]"] = set()

#: 按批次归属回收缓存，避免旧任务清理新批次的准备结果。
_PREPARE_CACHE: dict[str, "PreparedCorpus"] = {}


def drop_prepare_cache(artifact_id: str) -> None:
    """制品级联硬删路径的缓存清理（审查 I-2②）：无归属判断——制品已删，
    该 artifact 的一切编译缓存都是孤儿。幂等、纯内存操作（调用方包 try/except
    尽力而为，失败仅日志——删除主流程不受缓存清理影响）。"""
    _PREPARE_CACHE.pop(str(artifact_id), None)


@dataclass
class PreparedCorpus:
    """prepare 阶段产物（writing 阶段的取材账，内存缓存）。

    batch_id 是归属账（F1）：cancel/完结/失败释放缓存前比对该键——新一轮
    prepare 已覆盖同 artifact_id 缓存时旧任务不得动它。units 为摘要行
    （content_text 截 800 字——写作素材上限即 build_cluster_context 的
    per_unit_chars 口径）；clusters 保留 Cluster 全量（成员映射+digest
    取材）；glossary/open_questions 来自目录 LLM（专页生成源）。
    """

    batch_id: str
    units: list[dict[str, Any]]
    clusters: tuple[Cluster, ...]
    stats: dict[str, Any]
    glossary: list[dict[str, Any]]
    open_questions: list[dict[str, Any]]

    def fingerprint(self) -> str:
        digest = hashlib.sha256()
        for unit in self.units:
            digest.update(json.dumps(unit, sort_keys=True, ensure_ascii=False).encode())
        for cluster in self.clusters:
            parts = (cluster.cluster_id, cluster.heuristic_label, cluster.member_ids, cluster.digest_members)
            digest.update(json.dumps(parts, ensure_ascii=False).encode())
        return digest.hexdigest()


class CompileService:
    """编译管线编排（四入口 start/confirm_toc/status/cancel + 两后台阶段）。

    构造 ``(wdb, inputs_db, generation_client, wiki_service)``：wiki_service
    持有的 ArtifactService 提供角色前置（ROLE_DESIGN），其 _recompute_all_links
    提供全量链接重算（本服务不重复实现）。generation_client 为同步阻塞
    GenerationClient 协议实现（每次调用 asyncio.to_thread）。
    """

    def __init__(self, wdb: Any, inputs_db: Any, generation_client: Any,
                 wiki_service: Any) -> None:
        self._wdb = wdb
        self._inputs = inputs_db
        self._gen = generation_client
        self._wiki = wiki_service

    # ------------------------------------------------------ 公开入口

    async def start(
        self, user: dict[str, Any], artifact_id: str, *,
        expected_updated_at: Any = None, schema_token: Any = None,
        config: dict | None = None, legacy_auto_toc: bool = False,
    ) -> dict[str, Any]:
        """启动编译：ROLE_DESIGN + 新鲜度 → 守卫事务（查在飞/护栏/建批——
        INSERT 原子携带 state=preparing，审查 I-1 消除裸窗口 TOCTOU）→ 后台
        _run_prepare。返回 {batch_id, state}。

        在飞判定**只在守卫事务**（审查 F1）：进程内集合不作前置——cancel 后
        立刻重编不被批边界徘徊的旧任务误拒（旧批 DB 态已 cancelled，守卫
        放行才是正确语义）。"""
        await self._gate(user, artifact_id, expected_updated_at)
        actor = str(user["id"])

        async def prepare(conn: Any, art: dict, scopes: dict) -> dict:
            if expected_updated_at is not None and art["updated_at"] != _expected_dt(expected_updated_at):
                raise WikiError("stale_artifact")
            schema = await self._wdb.compile_schema(
                conn, art, user=actor, expected_token=_expected_dt(schema_token), check_token=config is not None,
                settings={"compile_config": self._resolve_config(config)} if config is not None else None)
            return {**self._planning_metadata(self._resolve_config(schema.get("compile_config")), scopes),
                    "legacy_auto_toc": legacy_auto_toc, "phase": "collecting", "rebuild": not legacy_auto_toc}

        guard = await self._inputs.try_start_guard(
            artifact_id, actor, max_units=MAX_UNITS, prepare=prepare)
        if guard.get("in_flight") is not None:
            raise WikiError("compile_in_progress")
        if not guard.get("sources"):
            raise WikiError("no_sources")
        batch = guard.get("batch")
        if batch is None:
            unit_total = int(guard.get("unit_total") or 0)
            if unit_total == 0:
                raise WikiError("no_units")
            raise WikiError(f"too_many_units:{unit_total}")
        batch_id = str(batch["batch_id"])
        self._spawn(artifact_id, self._run_prepare(batch_id, artifact_id))
        return {"batch_id": batch_id, "state": "preparing"}

    @staticmethod
    def _resolve_config(config: dict | None) -> dict:
        try:
            return compile_config(config)
        except ValueError as exc:
            raise WikiError(f"invalid_compile_config:{exc}") from None

    @staticmethod
    def _planning_metadata(config: dict, scopes: dict) -> dict:
        return {"compile_config_snapshot": config, "prepared_scopes": scopes,
                "prepared_source_order": list(scopes),
                "cluster_algorithm_version": CLUSTER_ALGORITHM_VERSION,
                "system_limits": {"max_units": MAX_UNITS, "max_pages": MAX_PAGES,
                                  "page_input_chars": PAGE_INPUT_CHARS, "unit_input_chars": UNIT_INPUT_CHARS},
                "prompt_version": {"toc": TOC_PROMPT_VERSION, "page": PAGE_PROMPT_VERSION,
                                   "quality": QUALITY_PROMPT_VERSION}}

    async def change_stage(self, user: dict, artifact_id: str, *, action: str, batch_id: str,
                           toc_version: int | None = None, schema_token: Any = None,
                           config: dict | None = None, directory_instruction: str | None = None) -> dict:
        """Move between human review stages with immutable snapshots in successor batches."""
        await self._gate(user, artifact_id)
        actor = str(user["id"])
        batch = await self._inputs.latest_compile_batch(artifact_id)
        if not batch or batch["batch_id"] != batch_id:
            raise WikiError("stale_artifact")
        previous = batch.get("details") or {}
        states = {"generate-toc": ("awaiting_clusters",), "recluster": ("awaiting_clusters",),
                  "back-to-clusters": ("awaiting_toc",), "regenerate-toc": ("awaiting_toc",),
                  "adjust-writing": ("awaiting_toc",),
                  "restore-toc": ("awaiting_clusters", "awaiting_toc", "failed", "cancelled")}[action]
        if previous.get("state") not in states:
            raise WikiError("invalid_compile_state")
        if previous.get("state") == "awaiting_toc" and previous.get("toc_version") != toc_version:
            raise WikiError("stale_artifact")
        fallback_id = previous.get("fallback_batch_id")
        if action != "adjust-writing" and previous.get("state") == "awaiting_toc" and previous.get("toc_candidate"):
            fallback_id = batch_id
        base = previous
        base_id = batch_id
        if action == "restore-toc":
            base_id = previous.get("fallback_batch_id")
            backup = await self._inputs.batch_state(base_id) if base_id else None
            if not backup or backup["artifact_id"] != artifact_id:
                raise WikiError("compile_candidate_unavailable")
            base = backup.get("details") or {}
            if not base.get("toc_candidate") or not base.get("schema_snapshot"):
                raise WikiError("compile_candidate_unavailable")
            fallback_id = batch_id if previous.get("state") == "awaiting_toc" else base.get("fallback_batch_id")
        old = self._resolve_config(base.get("compile_config_snapshot"))
        requested_config = self._resolve_config(config) if config is not None else None
        needs_clusters = action == "recluster" or (
            action == "regenerate-toc" and requested_config is not None and requested_config["cluster"] != old["cluster"])
        recovered = (None if needs_clusters
                     else await self._recover_prepared(artifact_id, base_id, base, verify_sources=True))
        selected_stage = ""

        async def prepare(conn: Any, art: dict, scopes: dict) -> dict:
            nonlocal selected_stage
            requested = config is not None or directory_instruction is not None
            read_token = action in ("generate-toc", "recluster", "restore-toc") or requested
            schema = await self._wdb.compile_schema(conn, art, user=actor,
                                                    expected_token=_expected_dt(schema_token), check_token=read_token)
            frozen = base.get("schema_snapshot") or schema
            directory = dict(frozen.get("directory") or {})
            prior_instruction = directory.get("generation_instruction", "")
            directory["generation_instruction"] = (prior_instruction if directory_instruction is None
                                                     else directory_instruction)
            if action == "restore-toc":
                if schema.get("page_types") != frozen.get("page_types"):
                    raise WikiError("compile_candidate_unavailable")
                resolved = old
            else:
                resolved = requested_config or self._resolve_config(schema.get("compile_config"))
                if action == "back-to-clusters":
                    resolved = old
            selected_stage = earliest_stage(old, resolved, directory_changed=(
                directory["generation_instruction"] != prior_instruction))
            compatible = recovered is not None and base.get("prepared_scopes") == scopes
            if action == "restore-toc" and not compatible:
                raise WikiError("compile_material_changed")
            if action == "generate-toc" and (not compatible or selected_stage == "clustering"):
                raise WikiError("compile_material_changed")
            if action == "adjust-writing":
                if selected_stage != "writing_pages":
                    raise WikiError("invalid_compile_config:此操作只接受正文写作和系统专页参数")
                if not compatible:
                    raise WikiError("compile_material_changed")
                if not base.get("toc_candidate") or not base.get("schema_snapshot"):
                    raise WikiError("compile_candidate_unavailable")

            snapshot = {**frozen, "directory": directory, "compile_config": resolved}
            values = {**self._planning_metadata(resolved, scopes), "fallback_batch_id": fallback_id,
                      "rebuild": bool(base.get("rebuild"))}
            if requested or action == "restore-toc":
                await self._wdb.compile_schema(conn, art, user=actor, settings={
                    "compile_config": resolved, "directory": directory})
            if action == "recluster" or not compatible or selected_stage == "clustering":
                selected_stage = "clustering"
                return {**values, "state": "preparing", "phase": "collecting",
                        **({"schema_snapshot": snapshot, "generate_after_prepare": True}
                           if action == "regenerate-toc" else {})}
            prepared = {key: base[key] for key in _PREPARED_FIELDS if key in base}
            if not prepared.get("prepared_batch_id"):
                prepared["prepared_batch_id"] = base_id
            if "prepared_source_order" not in prepared and recovered is not None:
                prepared["prepared_source_order"] = list(dict.fromkeys(
                    [unit["kb_id"] for unit in recovered.units] + list(scopes)))
            values.update(prepared)
            if action == "back-to-clusters":
                selected_stage = "awaiting_clusters"
                return {**values, "state": "awaiting_clusters", "phase": "awaiting_clusters"}
            # 兼容原先通过 regenerate-toc 提交仅写作参数的客户端。
            writing_only = action == "regenerate-toc" and selected_stage == "writing_pages" and resolved != old
            if action in ("restore-toc", "adjust-writing") or writing_only:
                return {**values, **{key: base[key] for key in _CANDIDATE_FIELDS if key in base},
                        "schema_snapshot": snapshot, "toc_version": 1,
                        "state": "awaiting_toc", "phase": "awaiting_toc"}
            selected_stage = "toc_generation"
            return {**values, "schema_snapshot": snapshot, "state": "generating_toc", "phase": "toc_generation"}

        result = await self._inputs.transition_compile(
            artifact_id, batch_id, actor, states=states, toc_version=toc_version, prepare=prepare,
            fork=action != "generate-toc")
        new_id = str(result["batch_id"])
        details = result["details"]
        state = details["state"]
        self._pop_cache_if_mine(artifact_id, batch_id)
        if state == "preparing":
            self._spawn(artifact_id, self._run_prepare(new_id, artifact_id))
        else:
            if recovered is not None:
                self._cache_prepared(artifact_id, new_id, recovered)
            if state == "generating_toc":
                self._spawn(artifact_id, self._run_generate_toc(new_id, artifact_id))
        return {"batch_id": new_id, "state": state, "rerun_from": selected_stage}

    async def confirm_toc(
        self, user: dict[str, Any], artifact_id: str, toc: Any, *,
        expected_updated_at: Any = None, batch_id: str | None = None,
        toc_version: int | None = None,
    ) -> dict[str, Any]:
        """确认目录（可编辑版）：必须 awaiting_toc；展开页数 > MAX_PAGES →
        422 too_many_pages（杜绝「确认了却静默截断」）；守卫写 toc+state=
        writing → 后台 _run_writing。"""
        await self._gate(user, artifact_id, expected_updated_at)
        batch = await self._inputs.latest_compile_batch(artifact_id)
        if batch is None:
            raise WikiError("compile_not_found")
        actual_id = str(batch["batch_id"])
        details = batch.get("details") or {}
        if str(details.get("state") or "") != "awaiting_toc":
            raise WikiError("invalid_compile_state")
        current_version = int(details.get("toc_version") or 0)
        if isinstance(toc, dict):
            if batch_id != actual_id or toc_version != current_version or not current_version:
                raise WikiError("stale_artifact")
            manifest = await self._compile_manifest(artifact_id)
            if details.get("rebuild"):
                toc = validate_candidate(toc, details, confirm=False, manifest=manifest)
                match_existing(toc, manifest)
            candidate = validate_candidate(toc, details, confirm=True, manifest=manifest)
            existing_keys = [page["page_key"] for page in walk_pages(candidate["nodes"]) if "page_key" in page]
            allocate_keys(candidate, manifest)
            prepared = await self._recover_prepared(artifact_id, actual_id, details)
            if prepared is None:
                raise WikiError("compile_material_changed")
            ok = await self._inputs.update_batch_details(
                actual_id, {"toc_candidate": candidate, "confirmed_tree": True, "existing_page_keys": existing_keys,
                            "toc": legacy_sections(candidate["nodes"], candidate=True),
                            "state": "writing", "phase": "writing_pages"},
                guard_states=["awaiting_toc"], guard_toc_version=current_version)
            if not ok:
                raise WikiError("stale_artifact")
            self._spawn(artifact_id, self._run_writing(actual_id, artifact_id, prepared))
            return {"state": "writing"}
        if current_version > 1:
            raise WikiError("stale_artifact")
        if details.get("compile_config_snapshot") and not details.get("legacy_auto_toc"):
            raise WikiError("invalid_toc")
        normalized = normalize_toc({
            "toc": toc,
            "glossary": details.get("glossary") or [],
            "open_questions": details.get("open_questions") or [],
        })
        if normalized is None:
            raise WikiError("invalid_toc")
        page_total = toc_page_count(normalized["toc"])
        if page_total == 0:
            # 零页目录（节全空 hints）——writing 展开无页直接完结无意义，
            # 与形状不符同走 422（审查 Minor）
            raise WikiError("invalid_toc")
        if page_total > MAX_PAGES:
            raise WikiError("too_many_pages")
        ok = await self._inputs.update_batch_details(
            actual_id, {"toc": normalized["toc"], "state": "writing",
                       "phase": "writing_pages"},
            guard_states=["awaiting_toc"], guard_toc_version=current_version)
        if not ok:
            raise WikiError("invalid_compile_state")
        self._spawn(artifact_id, self._run_writing(actual_id, artifact_id))
        return {"state": "writing"}

    @staticmethod
    def _can_rewrite(details: dict) -> bool:
        state = details.get("state")
        previous_rewrite = details.get("rewrite_of") and state in ("failed", "cancelled")
        return bool((state == "completed" or previous_rewrite) and
                    details.get("confirmed_tree") and details.get("schema_snapshot"))

    async def rewrite(self, user: dict, artifact_id: str, *, batch_id: str,
                      schema_token: Any = None, config: dict | None = None) -> dict:
        await self._gate(user, artifact_id)
        batch = await self._inputs.latest_compile_batch(artifact_id)
        if not batch or batch["batch_id"] != batch_id:
            raise WikiError("stale_artifact")
        details = batch.get("details") or {}
        if not self._can_rewrite(details):
            raise WikiError("invalid_compile_state")
        frozen = details.get("schema_snapshot")
        prior = self._resolve_config(details.get("compile_config_snapshot"))
        resolved = self._resolve_config(config) if config is not None else prior
        if earliest_stage(prior, resolved) != "writing_pages":
            raise WikiError("invalid_compile_config:沿用已确认目录重写时可调整正文写作和系统专页参数")
        prepared = await self._recover_prepared(artifact_id, batch_id, details)
        if prepared is None:
            raise WikiError("compile_material_changed")
        actor = str(user["id"])

        async def prepare(conn: Any, art: dict, scopes: dict) -> dict:
            if scopes != details.get("prepared_scopes"):
                raise WikiError("compile_material_changed")
            schema = await self._wdb.compile_schema(conn, art, user=actor, check_token=True,
                                                    expected_token=_expected_dt(schema_token))
            if schema.get("page_types") != frozen.get("page_types"):
                raise WikiError("compile_candidate_unavailable")
            await self._wdb.compile_schema(conn, art, user=actor, settings={"compile_config": resolved})
            carried = {key: details[key] for key in (*_PREPARED_FIELDS, *_CANDIDATE_FIELDS) if key in details}
            return {**self._planning_metadata(resolved, scopes), **carried, "state": "writing",
                    "phase": "writing_pages", "confirmed_tree": True, "rewrite_of": batch_id,
                    "schema_snapshot": {**frozen, "compile_config": resolved}}

        result = await self._inputs.transition_compile(
            artifact_id, batch_id, actor, states=(details["state"],), toc_version=None, prepare=prepare, fork=True,
        )
        new_id = str(result["batch_id"])
        self._spawn(artifact_id, self._run_writing(new_id, artifact_id, replace(prepared, batch_id=new_id)))
        return {"batch_id": new_id, "state": "writing", "rerun_from": "writing_pages"}

    async def page_candidates(self, user: dict, artifact_id: str, batch_id: str,
                              candidate_id: str | None = None) -> dict:
        await self._gate(user, artifact_id)
        return await self._wdb.read_page_candidates(artifact_id, batch_id, candidate_id)

    async def decide_page_candidate(self, user: dict, artifact_id: str, batch_id: str,
                                    candidate_id: str, decision: str, expected_updated_at: Any) -> dict:
        await self._gate(user, artifact_id)

        async def authorize(conn: Any, art: dict) -> None:
            await self._wiki._artifacts._assert_role(user, artifact_id, *ROLE_DESIGN, locked_artifact=art, conn=conn)

        return await self._wdb.decide_page_candidate(artifact_id, batch_id, candidate_id, str(user["id"]),
                                                     decision, _expected_dt(expected_updated_at), authorize)

    async def save_toc_candidate(self, user: dict[str, Any], artifact_id: str, *,
                                 batch_id: str, toc_version: int, toc: Any) -> dict[str, Any]:
        await self._gate(user, artifact_id)
        batch = await self._inputs.latest_compile_batch(artifact_id)
        if batch is None or str(batch["batch_id"]) != batch_id:
            raise WikiError("stale_artifact")
        details = batch.get("details") or {}
        if details.get("state") != "awaiting_toc":
            raise WikiError("invalid_compile_state")
        if details.get("toc_version") != toc_version:
            raise WikiError("stale_artifact")
        manifest = await self._compile_manifest(artifact_id)
        candidate = validate_candidate(toc, details, confirm=False, manifest=manifest)
        version = toc_version + 1
        ok = await self._inputs.update_batch_details(
            batch_id, {"toc_candidate": candidate, "toc_version": version,
                       "toc": legacy_sections(candidate["nodes"], candidate=True)},
            guard_states=["awaiting_toc"], guard_toc_version=toc_version)
        if not ok:
            raise WikiError("stale_artifact")
        return {"batch_id": batch_id, "toc_version": version, "toc_candidate": candidate}

    async def _compile_manifest(self, artifact_id: str) -> list[dict[str, Any]]:
        artifact = await self._wiki._artifacts._db.get_artifact(artifact_id)
        rev = 0 if artifact.get("draft_open") else int(artifact.get("current_revision") or 0)
        return await self._wdb.list_pages(artifact_id, revision=rev)

    async def _recover_prepared(self, artifact_id: str, batch_id: str, details: dict,
                                *, verify_sources: bool = True) -> PreparedCorpus | None:
        cached = _PREPARE_CACHE.get(artifact_id)
        expected = details.get("prepared_fingerprint")
        if not expected:
            return None
        if cached is not None and cached.batch_id == batch_id and not verify_sources:
            return cached
        sources = await self._inputs.list_sources(artifact_id)
        scopes = source_scopes(sources)
        if scopes != details.get("prepared_scopes"):
            return None
        for kb_id, dirs in scopes.items():
            if not await self._same_source(kb_id, dirs, details["source_fingerprint"].get(kb_id) or {}):
                return None
        if cached is not None and cached.batch_id == batch_id and cached.fingerprint() == expected:
            return replace(cached, glossary=details.get("glossary") or [],
                           open_questions=details.get("open_questions") or [])

        prepared_batch_id = details.get("prepared_batch_id")
        mapping = details.get("cluster_members")
        if mapping is None and prepared_batch_id and prepared_batch_id != batch_id:
            row = await self._inputs.batch_state(prepared_batch_id)
            if not row or row["artifact_id"] != artifact_id:
                return None
            original = row.get("details") or {}
            if original.get("prepared_fingerprint") != expected:
                return None
            if original.get("compile_config_snapshot", {}).get("cluster") != details.get(
                "compile_config_snapshot", {}
            ).get("cluster"):
                return None
            mapping = original.get("cluster_members")
        if mapping is not None and details.get("cluster_algorithm_version") != CLUSTER_ALGORITHM_VERSION:
            return None
        source_order = details.get("prepared_source_order") or [str(source["kb_id"]) for source in sources]
        if len(source_order) != len(scopes) or set(source_order) != set(scopes):
            return None
        units = []
        for kb_id in source_order:
            dirs = scopes[kb_id]
            units.extend(await self._inputs.collect_units(kb_id, dirs, include_embeddings=mapping is None,
                                                          max_rows=MAX_UNITS - len(units) + 1))
            if len(units) > MAX_UNITS or not await self._same_source(
                kb_id, dirs, details["source_fingerprint"].get(kb_id) or {}
            ):
                return None
        if mapping is None:
            # Batches created before the persisted cluster map can still be reconstructed.
            clusters = (await asyncio.to_thread(self._cluster, units, self._resolve_config(
                details.get("compile_config_snapshot")))).clusters
        else:
            clusters = tuple(Cluster(cluster["cluster_id"], tuple(cluster["member_ids"]), (),
                                     cluster["label"], tuple(cluster["digest_members"]),
                                     cluster["is_misc"]) for cluster in mapping)
        corpus = self._prepared_corpus(batch_id, units, clusters, details)
        return corpus if corpus.fingerprint() == expected else None

    async def _same_source(self, kb_id: str, dirs: list[str], fingerprint: dict) -> bool:
        current = await self._inputs.current_fingerprint(kb_id, dirs)
        return current.get("snapshots") == fingerprint.get("snapshots")

    @staticmethod
    def _cluster(units: list[dict], config: dict) -> Any:
        settings = config["cluster"]
        return cluster_units(units, sim_threshold=settings["assignment_threshold"],
                             merge_threshold=settings["merge_threshold"],
                             max_cluster=settings["max_cluster_size"])

    @staticmethod
    def _cache_prepared(artifact_id: str, batch_id: str, corpus: PreparedCorpus) -> None:
        _PREPARE_CACHE[artifact_id] = replace(corpus, batch_id=batch_id)

    @staticmethod
    def _prepared_corpus(batch_id: str, units: list[dict[str, Any]], clusters: tuple[Cluster, ...],
                         details: dict[str, Any]) -> PreparedCorpus:
        return PreparedCorpus(
            batch_id=batch_id,
            units=[{
                "representation_id": str(unit["representation_id"]),
                "kb_id": str(unit.get("kb_id") or ""), "snapshot_id": str(unit.get("snapshot_id") or ""),
                "content_text": str(unit.get("content_text") or "")[:UNIT_INPUT_CHARS],
                "directory_path": str(unit.get("directory_path") or ""),
            } for unit in units],
            clusters=clusters, stats=dict(details.get("stats") or {}),
            glossary=details.get("glossary") or [], open_questions=details.get("open_questions") or [],
        )

    async def status(
        self, user: dict[str, Any], artifact_id: str,
    ) -> dict[str, Any]:
        """编译进度（ROLE_DESIGN——编译过程含未发布内容，runtime 不可见）：
        {batch_id, state, progress, stats, conflicts, toc(awaiting_toc 时),
        error}。"""
        await self._gate(user, artifact_id)
        batch = await self._inputs.latest_compile_batch(artifact_id)
        if batch is None:
            raise WikiError("compile_not_found")
        details = batch.get("details") or {}
        out: dict[str, Any] = {
            "batch_id": str(batch.get("batch_id") or ""),
            "state": str(details.get("state") or ""),
            "phase": str(details.get("phase") or ""),
            "progress": details.get("progress")
            or {"batch": "0/0", "pages_done": 0},
            "stats": details.get("stats") or {},
            "conflicts": details.get("conflicts") or [],
            "error": details.get("error"),
        }
        if out["state"] == "awaiting_toc":
            out["toc"] = details.get("toc") or []
            for key in ("toc_candidate", "toc_version", "toc_clusters", "toc_page_types", "toc_type_labels"):
                if key in details:
                    out[key] = details[key]
            if details.get("toc_candidate"):
                out["toc_existing_pages"] = [
                    {k: p[k] for k in ("page_key", "title", "page_type")}
                    for p in await self._compile_manifest(artifact_id) if p["page_type"] not in SPECIAL_TYPES
                ]
        if details.get("failed_toc_pages"):
            out["failed_toc_pages"] = details["failed_toc_pages"]
        if details.get("rebuild"):
            out["rebuild"] = True
        if out["state"] in ("completed", "failed", "cancelled"):
            out["page_candidate_batches"] = await self._inputs.page_candidate_batches(artifact_id)
        if self._can_rewrite(details):
            out["can_rewrite"] = True
            keys = {p["page_key"] for p in walk_pages(details["toc_candidate"]["nodes"])}
            manifest = {p["page_key"]: p for p in await self._compile_manifest(artifact_id)}
            out["rewrite_scope"] = {"machine_pages": sum(manifest.get(k, {}).get("origin") == "machine" for k in keys),
                                    "manual_pages": sum(manifest.get(k, {}).get("origin") == "manual" for k in keys),
                                    "missing_pages": len(keys - manifest.keys())}
        for key in ("compile_config_snapshot", "system_limits", "parent_batch_id"):
            if key in details:
                out[key] = details[key]
        if out["state"] == "awaiting_clusters":
            out["clusters"] = details.get("cluster_summary", [])
        fallback = details.get("fallback_batch_id")
        if fallback and out["state"] in ("awaiting_clusters", "awaiting_toc", "failed", "cancelled"):
            saved = await self._inputs.batch_state(fallback)
            if saved and saved["artifact_id"] == artifact_id:
                prior = saved.get("details") or {}
                if prior.get("toc_candidate"):
                    out["previous_candidate"] = {"batch_id": fallback, "toc": prior["toc_candidate"],
                                                 "config": prior.get("compile_config_snapshot"),
                                                 "stats": prior.get("stats") or {}}
        return out

    async def apply_rebuild(self, user: dict[str, Any], artifact_id: str, batch_id: str) -> dict[str, str]:
        await self._gate(user, artifact_id)
        state = await self._inputs.finish_rebuild(artifact_id, batch_id, str(user["id"]))
        return {"state": state}

    async def cancel(
        self, user: dict[str, Any], artifact_id: str, *, target_batch_id: str | None = None,
    ) -> dict[str, Any]:
        """取消：在飞态 → 守卫写 {state: cancelled}（审查 F2：守卫=在飞态
        白名单——读写间隙竞态翻到 completed/failed 时不覆写）；同时释放本批
        的 _PREPARE_CACHE（审查 F7：awaiting_toc 取消即弃语料账，带 batch_id
        归属判断——新一轮已覆盖缓存则不动）。writing 后台任务在批边界按
        **本批** batch_id 读 state 停止（F1）。终态 → 409
        invalid_compile_state。不做乐观锁校验——取消是安全操作，且编译页写
        持续推令牌，校验必假阳性。"""
        await self._gate(user, artifact_id)
        batch = await self._inputs.latest_compile_batch(artifact_id)
        if batch is None:
            raise WikiError("compile_not_found")
        batch_id = str(batch["batch_id"])
        if target_batch_id is not None and target_batch_id != batch_id:
            raise WikiError("stale_artifact")
        state = str((batch.get("details") or {}).get("state") or "")
        if state not in _INFLIGHT_STATES:
            raise WikiError("invalid_compile_state")
        ok = await self._inputs.update_batch_details(
            batch_id, {"state": "cancelled"},
            guard_states=list(_INFLIGHT_STATES))
        if not ok:
            # 读写间隙状态已离在飞集（终态竞态）——对用户语义同 invalid
            raise WikiError("invalid_compile_state")
        self._pop_cache_if_mine(artifact_id, batch_id)
        return {"state": "cancelled"}

    # ------------------------------------------------------ prepare 阶段

    async def _run_prepare(self, batch_id: str, artifact_id: str) -> None:
        try:
            row = await self._inputs.batch_state(batch_id)
            if not row or (row["details"] or {}).get("state") != "preparing":
                return
            details = row["details"] or {}
            config = self._resolve_config(details.get("compile_config_snapshot"))
            scopes = details["prepared_scopes"]
            if scopes != source_scopes(await self._inputs.list_sources(artifact_id)):
                await self._fail(batch_id, "compile_material_changed", ("preparing",))
                return
            units: list[dict] = []
            source_fingerprint: dict[str, dict] = {}
            for kb_id in details.get("prepared_source_order", list(scopes)):
                dirs = scopes[kb_id]
                fingerprint = await self._inputs.current_fingerprint(kb_id, dirs)
                units.extend(await self._inputs.collect_units(kb_id, dirs, max_rows=MAX_UNITS - len(units) + 1))
                if len(units) > MAX_UNITS:
                    await self._fail(batch_id, f"too_many_units:{len(units)}", ("preparing",))
                    return
                if not await self._same_source(kb_id, dirs, fingerprint):
                    await self._fail(batch_id, "compile_material_changed", ("preparing",))
                    return
                source_fingerprint[kb_id] = fingerprint
            if not units:
                await self._fail(batch_id, "no_units", ("preparing",))
                return
            if not await self._inputs.update_batch_details(
                batch_id, {"phase": "clustering"}, guard_states=["preparing"]
            ):
                return
            result = await asyncio.to_thread(self._cluster, units, config)
            prepared = self._prepared_corpus(batch_id, units, result.clusters, {"stats": result.stats})
            summary = self._cluster_rows(result.clusters)
            patch = {
                "state": "awaiting_clusters", "phase": "awaiting_clusters",
                "stats": prepared.stats, "cluster_summary": summary, "clusters_digest": summary,
                "source_fingerprint": source_fingerprint,
                "prepared_fingerprint": prepared.fingerprint(), "prepared_batch_id": batch_id,
                "cluster_members": [
                    {"cluster_id": cluster.cluster_id, "label": cluster.heuristic_label,
                     "member_ids": cluster.member_ids, "digest_members": cluster.digest_members,
                     "is_misc": cluster.is_misc} for cluster in result.clusters
                ],
            }
            for kb_id, fingerprint in source_fingerprint.items():
                await self._inputs.update_fingerprint(artifact_id, kb_id, fingerprint, batch_id=batch_id)
            if details.get("generate_after_prepare") or details.get("legacy_auto_toc"):
                schema = details.get("schema_snapshot")
                if schema is None:
                    schema = (await self._wdb.get_schema(artifact_id, draft=True))["schema"]
                patch.update(state="generating_toc", phase="toc_generation",
                             schema_snapshot={**schema, "compile_config": config})
            if await self._inputs.update_batch_details(batch_id, patch, guard_states=["preparing"]):
                self._cache_prepared(artifact_id, batch_id, prepared)
                if patch["state"] == "generating_toc":
                    await self._run_generate_toc(batch_id, artifact_id)
        except Exception as exc:  # noqa: BLE001
            logger.exception("wiki 取材或聚类失败 artifact=%s", artifact_id)
            await self._fail(batch_id, f"prepare_failed:{type(exc).__name__}", ("preparing",))
            self._pop_cache_if_mine(artifact_id, batch_id)

    @staticmethod
    def _cluster_rows(clusters: Any) -> list[dict]:
        return [{"cluster_id": cluster.cluster_id, "label": cluster.heuristic_label,
                 "members": len(cluster.member_ids)}
                for cluster in sorted(clusters, key=lambda c: (-len(c.member_ids), c.cluster_id))]

    async def _run_generate_toc(self, batch_id: str, artifact_id: str) -> None:
        try:
            row = await self._inputs.batch_state(batch_id)
            if not row or (row["details"] or {}).get("state") != "generating_toc":
                return
            details = row["details"]
            prepared = await self._recover_prepared(artifact_id, batch_id, details)
            if prepared is None:
                await self._fail(batch_id, "compile_material_changed", ("generating_toc",))
                return
            schema = details["schema_snapshot"]
            config = details["compile_config_snapshot"]
            definitions = [p for p in schema["page_types"] if p["key"] not in SPECIAL_TYPES]
            top_clusters = self._planning_clusters(prepared, config["toc_top_clusters"])
            units_lookup = {u["representation_id"]: u for u in prepared.units}
            result = await self._toc_llm(
                artifact_id, prepared, units_lookup, definitions, schema,
                regeneration_id=batch_id if details.get("fallback_batch_id") or details.get("rebuild") else None,
            )
            if result is None:
                await self._fail(batch_id, "toc_generation_failed", ("generating_toc",))
                return
            match_existing(result["toc_candidate"], await self._compile_manifest(artifact_id))
            included_units = len({rid for cluster in top_clusters for rid in cluster.member_ids})
            folded = self._planning_clusters(prepared, len(prepared.clusters))[len(top_clusters):]
            patch = {
                **result, "state": "awaiting_toc", "phase": "awaiting_toc", "toc_version": 1,
                "toc_page_types": [p["key"] for p in definitions],
                "toc_type_labels": {p["key"]: p["name"] for p in definitions},
                "toc_page_definitions": {p["key"]: p for p in definitions},
                "toc_clusters": self._cluster_rows(top_clusters),
                "stats": {**prepared.stats, "toc_cluster_count": len(top_clusters),
                          "toc_unit_count": included_units, "folded_cluster_count": len(folded),
                          "folded_unit_count": sum(len(c.member_ids) for c in folded)},
            }
            if await self._inputs.update_batch_details(batch_id, patch, guard_states=["generating_toc"]):
                self._cache_prepared(artifact_id, batch_id, replace(
                    prepared, stats=patch["stats"], glossary=result["glossary"],
                    open_questions=result["open_questions"]))
        except Exception as exc:  # noqa: BLE001
            logger.exception("wiki 目录生成失败 artifact=%s", artifact_id)
            await self._fail(batch_id, f"toc_generation_failed:{type(exc).__name__}", ("generating_toc",))
        finally:
            row = await self._inputs.batch_state(batch_id)
            if not row or (row["details"] or {}).get("state") != "awaiting_toc":
                self._pop_cache_if_mine(artifact_id, batch_id)

    async def _toc_llm(
        self, artifact_id: str, result: Any, units_lookup: dict[str, Any],
        definitions: list[dict[str, Any]], schema: dict[str, Any], *, regeneration_id: str | None = None,
    ) -> dict[str, Any] | None:
        """目录 LLM：一次生成 + 至多一次修复重试（页数超限/解析失败重发带
        压缩注记——payload 含注记故幂等键不同，不命中旧缓存）。返回归一对象
        或 None（两次均不可用）。"""
        config = self._resolve_config(schema.get("compile_config"))
        top_n = config["toc_top_clusters"]
        target = config["toc_target_pages"]
        payload = {
            "clusters": self._toc_cluster_lines(result, units_lookup, top_n),
            "page_cap": MAX_PAGES,
            "target_pages": target,
            "page_types": [f"{p['key']}（{p['name']}）{p.get('description', '')}" for p in definitions],
            "directory": schema.get("directory", {}).get("generation_instruction", ""),
        }
        allowed_ids = {c.cluster_id for c in self._planning_clusters(result, top_n)}
        page_types = [p["key"] for p in definitions]
        for attempt in range(2):
            note = "" if attempt == 0 else "\n\n" + TOC_RETRY_NOTE
            key_data = {"payload": payload, "retry_note": note}
            if regeneration_id:
                key_data["regeneration_id"] = regeneration_id
            idem = _generation_key(
                "wiki-toc", TOC_PROMPT_VERSION, "json_object",
                key_data,
            )
            messages = [
                {"role": "system", "content": TOC_SYSTEM},
                {"role": "user",
                 "content": "可用页型\n" + "\n".join(payload["page_types"])
                 + "\n\n目录组织说明\n" + payload["directory"]
                 + (f"\n\n普通待写页建议约 {target} 页，按素材完整性调整。" if target else "")
                 + "\n\n素材簇\n" + "\n".join(payload["clusters"]) + note},
            ]
            try:
                raw = await self._generate(
                    artifact_id, messages,
                    expected_output_type="json_object",
                    idempotency_key=idem, pipeline_stage="wiki_compile",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "wiki TOC 生成调用失败 attempt=%s/2 artifact=%s reason=%s",
                    attempt + 1, artifact_id, exc, exc_info=True)
                continue
            parsed = model_candidate(raw, allowed_ids, page_types)
            if parsed is None:
                logger.warning(
                    "wiki TOC 结构校验失败 attempt=%s/2 artifact=%s reason=%s",
                    attempt + 1, artifact_id, toc_validation_error(raw))
                continue
            page_count = toc_page_count(parsed["toc"])
            if page_count > MAX_PAGES:
                logger.warning("wiki TOC 页数超限 attempt=%s/2 artifact=%s pages=%s limit=%s",
                               attempt + 1, artifact_id, page_count, MAX_PAGES)
                continue
            return parsed
        return None

    @staticmethod
    def _planning_clusters(result: Any, top_n: int = TOC_TOP_CLUSTERS) -> list[Cluster]:
        return sorted(result.clusters, key=lambda c: (-len(c.member_ids), c.cluster_id))[:top_n]

    @staticmethod
    def _toc_cluster_lines(
        result: Any, units_lookup: dict[str, Any], top_n: int = TOC_TOP_CLUSTERS,
    ) -> list[str]:
        """目录 LLM 输入：按成员数 top-TOC_TOP_CLUSTERS 簇（id/标签/代表句/
        目录 top3）+ 折叠统计行（决策3：输入有界）。"""
        ordered = sorted(
            result.clusters,
            key=lambda c: (-len(c.member_ids), c.cluster_id))
        lines: list[str] = []
        for cluster in ordered[:top_n]:
            rep = ""
            if cluster.digest_members:
                unit = units_lookup.get(cluster.digest_members[0])
                rep = str((unit or {}).get("content_text") or "")[
                    :_REPRESENTATIVE_CHARS]
            dir_counts: dict[str, int] = {}
            for rid in cluster.member_ids:
                dp = str((units_lookup.get(rid) or {}).get(
                    "directory_path") or "")
                dir_counts[dp] = dir_counts.get(dp, 0) + 1
            top_dirs = [d for d, _ in sorted(
                dir_counts.items(), key=lambda kv: (-kv[1], kv[0]))
                [:_TOP_DIRS]]
            lines.append(
                f"- 簇 {cluster.cluster_id}（{len(cluster.member_ids)} 单元）："
                f"{cluster.heuristic_label}｜代表句：{rep}"
                f"｜目录：{'、'.join(top_dirs) or '（根）'}")
        folded = ordered[top_n:]
        if folded:
            folded_units = sum(len(c.member_ids) for c in folded)
            lines.append(f"-（另有 {len(folded)} 个小簇共 {folded_units} 单元，"
                         "已折叠，勿为其生成页面）")
        return lines

    # ------------------------------------------------------ writing 阶段

    async def _run_writing(self, batch_id: str, artifact_id: str,
                           prepared: PreparedCorpus | None = None) -> None:
        """后台②：确认目录展开 → 25 页/批簇级写作（批间约束注入）→ 每批后
        全量链接重算 → 页级引用校验 → 质量 LLM 一次 → 专页 → 守卫完结。

        停止位一律按**本批** batch_id 读 state（审查 F1——僵尸任务查 latest
        会误读新轮的在飞态）：本批 state ≠ writing 即停（cancel 抢先/任何
        状态漂移），缓存释放带归属判断（新一轮已覆盖则不动）。"""
        rebuild = False
        try:
            prepared = prepared or _PREPARE_CACHE.get(artifact_id)
            batch = await self._inputs.batch_state(batch_id)
            if batch is None:
                # 批行已消失（制品级联硬删）——孤儿缓存一并释放（审查 I-2①）
                self._pop_cache_if_mine(artifact_id, batch_id)
                return
            details = batch.get("details") or {}
            user = str(batch.get("created_by") or "wiki_compile")
            if str(details.get("state") or "") != "writing":
                # 启动即非在飞（cancel 在 spawn 后抢先）——静默停
                self._pop_cache_if_mine(artifact_id, batch_id)
                return
            if prepared is None or prepared.batch_id != batch_id:
                prepared = (await self._recover_prepared(artifact_id, batch_id, details)
                            if details.get("confirmed_tree") else None)
            if prepared is None:
                await self._fail(
                    batch_id, "prepare cache lost——服务可能重启，请重新编译",
                    ("writing",))
                return
            candidate = details.get("toc_candidate") if details.get("confirmed_tree") else None
            rebuild = bool(candidate and details.get("rebuild"))
            base = None
            manual_pages = []
            if rebuild:
                artifact = await self._wiki._artifacts._db.get_artifact(artifact_id)
                if artifact is None:
                    raise WikiError("artifact_not_found")
                old_toc = await self._wdb.get_draft_toc(artifact_id)
                base = rebuild_base(artifact, (old_toc or {}).get("updated_at"))
                revision = 0 if base["draft_open"] else base["revision"]
                manual_pages = [p for p in await self._wdb.list_pages(artifact_id, revision=revision)
                                if p["origin"] == "manual"]
            else:
                await self._wdb.ensure_draft(artifact_id, compile_batch_id=batch_id)
            frozen_schema = details.get("schema_snapshot")
            definitions = dict(details.get("toc_page_definitions") or {})
            if frozen_schema is not None:
                definitions = wiki_page_types(frozen_schema)
            default_topic = wiki_page_types(legacy_wiki_schema())["topic"]
            if candidate is not None:
                pages, digest = expand_candidate(candidate)
            else:
                pages = expand_toc_pages(details.get("toc") or [])
                digest = toc_digest_text(details.get("toc") or [])
            known_keys = set(details.get("existing_page_keys", details.get("reuse_keys", [])))
            for page in pages:
                page["definition"] = definitions.get(page["page_type"], default_topic)
            existing = manual_pages if rebuild else await self._wdb.list_pages(artifact_id, revision=0)
            known_page_keys = [p["page_key"] for p in existing]
            manual_keys = set(known_page_keys) if rebuild else set()
            dropped_pages = max(0, len(pages) - MAX_PAGES)
            if dropped_pages:
                pages = pages[:MAX_PAGES]   # 防御性截断（confirm 已拦 >200）
            units_lookup = {
                str(u["representation_id"]): u for u in prepared.units}
            clusters_by_id = {c.cluster_id: c for c in prepared.clusters}
            config = self._resolve_config(details.get("compile_config_snapshot"))
            batch_size = config["pages_per_batch"] if candidate is not None else PAGES_PER_BATCH
            material_limit = config["writing_units_per_cluster"] if candidate is not None else None
            total_batches = max(
                1, (len(pages) + batch_size - 1) // batch_size)

            preparation_stats = {key: value for key, value in prepared.stats.items()
                                 if key in {"cluster_count", "embedded_ratio", "unit_count"}
                                 or key.startswith(("toc_", "folded_", "unclustered"))}
            stats: dict[str, Any] = {
                "pages_written": 0, "failed_pages": 0,
                "dropped_pages": dropped_pages, "broken_links": 0,
                "dangling_pages": 0, "page_candidates": 0, "reused_pages": 0,
            }
            conflicts: list[dict[str, Any]] = []
            written: list[dict[str, Any]] = []
            provenance_by_key: dict[str, list[Any]] = {}
            materials: dict[str, list[str]] = {}
            constraint = ""
            rebuild_broken: list[dict[str, Any]] = []
            stage_page = (self._rebuild_stager(artifact_id, batch_id, pages, manual_pages, definitions, rebuild_broken)
                          if rebuild else None)

            for batch_idx in range(total_batches):
                # 批边界停止位（决策1+F1：本批 state 非 writing 即停——cancel
                # 抢先 / 僵尸批次的终态都在此感知）
                own = await self._inputs.batch_state(batch_id)
                if own is None or str(((own.get("details") or {})
                                       .get("state") or "")) != "writing":
                    self._pop_cache_if_mine(artifact_id, batch_id)
                    return
                chunk = pages[batch_idx * batch_size:(batch_idx + 1) * batch_size]
                for page in chunk:
                    if not await self._is_writing(batch_id):
                        self._pop_cache_if_mine(artifact_id, batch_id)
                        return
                    if page.get("page_key") in manual_keys:
                        continue
                    await self._write_one_topic_page(
                        artifact_id, page, pages, digest,
                        constraint, units_lookup,
                        clusters_by_id, user, stats, conflicts, written,
                        provenance_by_key, material_limit=material_limit, materials=materials,
                        compile_batch_id=batch_id, require_existing=bool(details.get("rewrite_of"))
                        or page.get("page_key") in known_keys, rewrite=rebuild or bool(details.get("rewrite_of")),
                        known_page_keys=known_page_keys, stage_page=stage_page)
                    await self._inputs.update_batch_details(batch_id, {
                        "progress": {"batch": f"{batch_idx + 1}/{total_batches}",
                                     "pages_done": stats["pages_written"]},
                        "stats": {**preparation_stats, **stats}, "writing_materials": materials,
                        "conflicts": conflicts,
                    }, guard_states=["writing", "cancelled"])
                if not await self._is_writing(batch_id):
                    self._pop_cache_if_mine(artifact_id, batch_id)
                    return
                # 每批后：全量链接重算 + 本批断链注入下批约束（§4.2 ④）
                if rebuild:
                    broken = rebuild_broken
                else:
                    await self._wiki._recompute_all_links(artifact_id, compile_batch_id=batch_id)
                    edges = await self._wdb.list_links(artifact_id, revision=0)
                    broken = [e for e in edges if str(e.get("status")) == "broken"]
                stats["broken_links"] = len(broken)
                constraint = constraint_text(broken)
                await self._inputs.update_batch_details(batch_id, {
                    "progress": {
                        "batch": f"{batch_idx + 1}/{total_batches}",
                        "pages_done": int(stats["pages_written"]),
                    },
                    "stats": {**preparation_stats, **stats},
                    "conflicts": [dict(c) for c in conflicts],
                })

            # 末批复查（审查 F8）：页写完到质量调用之间的窗口里 cancel 落地
            # → 跳过质量+专页直接停（不落 completed/row_count）。
            own = await self._inputs.batch_state(batch_id)
            if own is None or str(((own.get("details") or {})
                                   .get("state") or "")) != "writing":
                self._pop_cache_if_mine(artifact_id, batch_id)
                return

            if rebuild and stats["failed_pages"] and not written:
                await self._fail(batch_id, "本轮待写页面均未生成，已保留原草稿。", ("writing",))
                self._pop_cache_if_mine(artifact_id, batch_id)
                return

            # 页级进度已落库；质量与专页仍在运行，不能将末批写完误报为完成。
            await self._inputs.update_batch_details(
                batch_id, {"phase": "quality_check"},
                guard_states=["writing"])
            # 质量 LLM（一次）+ 专页生成（模板在 wiki_compile_pages）
            quality = await self._quality_llm(artifact_id, written)
            if not await self._inputs.update_batch_details(
                batch_id, {"phase": "finishing"},
                guard_states=["writing"]):
                self._pop_cache_if_mine(artifact_id, batch_id)
                return
            special = config["special_page_limits"]
            derived = await write_derived_pages(
                self._wdb, artifact_id, user, quality,
                prepared.glossary, prepared.open_questions,
                provenance_by_key, written, preserve_existing=candidate is not None,
                glossary_limit=special["glossary"], question_limit=special["open_question"],
                compile_batch_id=batch_id, stage_page=stage_page)
            stats.update(derived)
            stats["conflicts_n"] = len(conflicts)
            included = {p["page_key"] for p in written}
            report = {}
            if candidate is not None:
                satisfied = (manual_keys if rebuild else {conflict["page_key"] for conflict in conflicts}) | included
                report["failed_toc_pages"] = [
                    {k: p[k] for k in ("node_id", "title", "page_key", "failure_reason") if k in p}
                    for p in pages if p["page_key"] not in satisfied
                ]
            result = {
                "state": "completed",
                "phase": "completed",
                "stats": {**preparation_stats, **stats},
                "progress": {
                    "batch": f"{total_batches}/{total_batches}",
                    "pages_done": int(stats["pages_written"]),
                },
                "conflicts": [dict(c) for c in conflicts],
                **report,
            }
            if rebuild:
                await self._inputs.finish_rebuild(artifact_id, batch_id, user, result={**result, "rebuild_base": base})
            else:
                manifest = await self._wdb.list_pages(artifact_id, revision=0)
                toc = (compiled_tree(candidate, manifest, included) if candidate is not None else
                       derive_compile_toc(manifest, details.get("toc") or []))
                await self._inputs.complete_batch(batch_id, result, row_count=int(stats["pages_written"]),
                                                  draft_toc=(artifact_id, toc, user))
            self._pop_cache_if_mine(artifact_id, batch_id)
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, WikiError) and exc.code == "invalid_compile_state" and not await self._is_writing(batch_id):
                self._pop_cache_if_mine(artifact_id, batch_id)
                return
            logger.exception("wiki 编译 writing 失败 artifact=%s", artifact_id)
            error = ("编译期间草稿已变更，已保留当前草稿。请重新编译。"
                     if rebuild and isinstance(exc, WikiError) and exc.code == "stale_artifact"
                     else f"writing_failed:{type(exc).__name__}")
            await self._fail(batch_id, error, ("preparing", "writing"))
            self._pop_cache_if_mine(artifact_id, batch_id)

    def _rebuild_stager(
        self, artifact_id: str, batch_id: str, pages: list[dict], manual_pages: list[dict],
        definitions: dict, broken: list[dict[str, Any]],
    ) -> PageStager:
        manual_keys = {page["page_key"] for page in manual_pages}
        ordinary_keys = {page["page_key"] for page in pages}
        targets = wiki_page_targets([
            *({"page_key": page["page_key"], "frontmatter": {"aliases": [page["title"]]}}
              for page in pages if page["page_key"] not in manual_keys),
            *({"page_key": page["page_key"], "frontmatter": {"aliases": page.get("aliases", [])}}
              for page in manual_pages),
        ])

        async def stage(page: dict[str, Any]) -> str:
            if page["page_key"] in manual_keys or (page["page_type"] in SPECIAL_TYPES
                                                  and page["page_key"] in ordinary_keys):
                return "conflict"
            definition = definitions.get(page["page_type"])
            if definition is not None:
                page["body_md"] = annotate_legacy_wiki_body(page["body_md"], definition)
            outcome = await self._inputs.stage_rebuild_page(artifact_id, batch_id, page)
            if outcome == "written":
                broken.extend(edge for edge in compute_page_edges([page], targets=targets)
                              if edge["status"] == "broken")
            return outcome

        return stage

    async def _write_one_topic_page(
        self, artifact_id: str, page: dict[str, Any],
        pages: list[dict[str, Any]], digest: str, constraint: str,
        units_lookup: dict[str, Any],
        clusters_by_id: dict[str, Cluster], user: str,
        stats: dict[str, Any], conflicts: list[dict[str, Any]],
        written: list[dict[str, Any]],
        provenance_by_key: dict[str, list[Any]], *, material_limit: int | None = None,
        materials: dict[str, list[str]] | None = None, compile_batch_id: str | None = None,
        require_existing: bool = False, rewrite: bool = False, known_page_keys: list[str],
        stage_page: PageStager | None = None,
    ) -> None:
        """单页写作子步（页生成→取材账→flags→origin 保护写），失败页跳过
        计数。参数多但均为热路径共享只读账——拆方法保 _run_writing 主干可读。"""
        try:
            key = page.get("page_key") or normalize_page_key(str(page["title"]))
        except WikiError:
            stats["failed_pages"] += 1
            return
        baseline = await self._wdb.get_page(artifact_id, 0, key) if stage_page is None else None
        if baseline is None and require_existing and stage_page is None:
            page["failure_reason"] = "原页面已删除"
            stats["failed_pages"] += 1
            return
        if baseline is not None and baseline.get("origin") == "manual":
            conflicts.append({"page_key": key, "manual_title": baseline["title"],
                              "machine_title": str(page["title"])})
            return
        try:
            proposed_keys = [p.get("page_key") or normalize_page_key(p["title"]) for p in pages if p is not page]
            other_keys = [k for k in dict.fromkeys(proposed_keys + known_page_keys) if k != key]
            generated, supplied_ids = await self._generate_page(
                artifact_id, page, digest, constraint, units_lookup,
                clusters_by_id, other_keys, material_limit=material_limit, materials=materials,
                page_key=key, rewrite_batch_id=compile_batch_id if rewrite else None)
            if isinstance(generated, dict):
                body = generated.get("body_md")
                if not isinstance(body, str) or not body.strip():
                    raise ValueError("缺少 Markdown 正文")
                fields = generated.get("frontmatter")
                configured = {field["key"] for field in page["definition"].get("metadata_fields", [])}
                metadata = {k: v for k, v in fields.items() if k in configured} if isinstance(fields, dict) else {}
            else:
                body, metadata = generated, {}
        except Exception:  # noqa: BLE001
            # 单页终态失败跳过计数（llm_service 任务通道内部已 3 次退避重试）
            stats["failed_pages"] += 1
            logger.warning("wiki 页写作失败（跳过）artifact=%s title=%s",
                           artifact_id, page.get("title"))
            return
        member_units, member_ids, tags = self._page_members(
            page, clusters_by_id, units_lookup)
        if supplied_ids is not None:
            member_ids = supplied_ids
        cited = extract_src_refs(str(body))
        valid_cited = [r for r in cited if r in member_ids]
        unit_ids = (valid_cited or member_ids[:PROVENANCE_FALLBACK_IDS])
        provenance = group_provenance(unit_ids, member_units)
        # 悬空判定口径=页簇成员并集（审查 Minor：与 provenance 记账同口径，
        # 跨簇引用编译期即捕获——「编译干净发布却 blocking」接缝消除）
        flags = page_flags(
            str(page.get("page_type") or "topic"),
            provenance, str(body), set(member_ids))
        if flags.get("dangling_refs"):
            stats["dangling_pages"] += 1
        outcome = await write_machine_page(
            self._wdb, artifact_id, page_key=key, title=str(page["title"]),
            page_type=str(page.get("page_type") or "topic"),
            frontmatter={
                **metadata,
                "type": page.get("page_type") or "topic",
                "aliases": [str(page["title"])],
                "tags": tags,
            },
            body_md=str(body), provenance=provenance, flags=flags,
            ordinal=int(page["ordinal"]), user=user, preserve_existing="node_id" in page,
            compile_batch_id=compile_batch_id, baseline=baseline, stage_page=stage_page,
        )
        if outcome == "candidate_too_large":
            page["failure_reason"] = "更新建议超出暂存容量"
            stats["failed_pages"] += 1
            return
        if outcome == "conflict":
            existing = await self._wdb.get_page(artifact_id, 0, key)
            conflicts.append({
                "page_key": key,
                "manual_title": str((existing or {}).get("title") or ""),
                "machine_title": str(page["title"]),
            })
            return
        if outcome == "candidate":
            stats["page_candidates"] += 1
        elif outcome == "reused":
            stats["reused_pages"] += 1
        else:
            stats["pages_written"] += 1
        if outcome in ("candidate", "reused") and baseline is not None:
            # Quality checks use the draft that readers can actually see.
            body, provenance = baseline["body_md"], baseline["provenance"]
        provenance_by_key[key] = provenance
        written.append({
            "page_key": key, "title": baseline["title"] if outcome in ("candidate", "reused") and baseline else str(page["title"]),
            "summary": blockquote_of(str(body)),
        })

    @staticmethod
    def _page_members(
        page: dict[str, Any], clusters_by_id: dict[str, Cluster],
        units_lookup: dict[str, Any],
    ) -> tuple[dict[str, dict[str, Any]], list[str], list[str]]:
        """页的取材账：簇成员 rid→unit 映射、保序成员 id 清单、tags（簇标签
        词——多簇取首簇）。"""
        member_units: dict[str, dict[str, Any]] = {}
        member_ids: list[str] = []
        tags: list[str] = tags_from_label("", str(page.get("title") or ""))
        for cid in page.get("cluster_ids") or []:
            cluster = clusters_by_id.get(str(cid))
            if cluster is None:
                continue
            if not member_ids:
                tags = tags_from_label(
                    cluster.heuristic_label, str(page.get("title") or ""))
            for rid in cluster.member_ids:
                if rid in member_units:
                    continue
                unit = units_lookup.get(rid)
                if unit is not None:
                    member_units[rid] = unit
                    member_ids.append(rid)
        return member_units, member_ids, tags

    async def _generate_page(
        self, artifact_id: str, page: dict[str, Any], digest: str,
        constraint: str, units_lookup: dict[str, Any],
        clusters_by_id: dict[str, Cluster], other_keys: list[str], *,
        material_limit: int | None, materials: dict[str, list[str]] | None, page_key: str,
        rewrite_batch_id: str | None = None,
    ) -> tuple[str | dict[str, Any], list[str] | None]:
        """按本批页型、目录约束和实际选中的切片生成单页正文及属性。"""
        payload = {
            "title": str(page["title"]),
            "page_type": str(page.get("page_type") or "topic"),
            "toc": digest,
            "page_keys": other_keys, "constraints": constraint,
        }
        definition = page["definition"]
        structured = material_limit is not None
        system = PAGE_SYSTEM_HEAD + (PAGE_JSON_OUTPUT if structured else "只输出 Markdown 正文。")
        system += "\n\n全局目录：\n" + digest
        payload["definition"] = definition
        system += "\n\n页型定义\n" + json.dumps(definition, ensure_ascii=False)
        if other_keys:
            system += ("\n\n可用页键清单（相关页面双链只准用这些键）：\n"
                       + "、".join(other_keys))
        if constraint:
            system += "\n\n批间约束（前批产生的断链，避免重蹈）：\n" + constraint
        user_head = (
            f"页面标题：{page['title']}\n页面类型："
            f"{page.get('page_type') or 'topic'}\n\n"
            "取材素材（引用只准用其中 [[src:]] 标记的 unit id）：\n"
        )
        selected_clusters = [clusters_by_id[cid] for cid in page.get("cluster_ids", []) if cid in clusters_by_id]
        supplied_ids = None
        if material_limit is None:
            context_text = "\n\n".join(filter(None, (build_cluster_context(cluster, units_lookup)
                                                    for cluster in selected_clusters)))
        else:
            context_text, supplied_ids = self._writing_context(
                selected_clusters, units_lookup, material_limit, PAGE_INPUT_CHARS - len(system) - len(user_head))
            if not supplied_ids:
                raise ValueError("写作输入预算不足，或没有可用素材")
            if materials is not None:
                materials[page_key] = supplied_ids
        payload["context"] = context_text
        user_content = user_head + (context_text or "（无素材——只写目录性概述，不编造引用）")
        output_type = "json_object" if structured else "text"
        if rewrite_batch_id is not None:
            payload["rewrite_batch_id"] = rewrite_batch_id
        idem = _generation_key("wiki-page", PAGE_PROMPT_VERSION, output_type, payload)
        result = await self._generate(
            artifact_id,
            [{"role": "system", "content": system},
             {"role": "user", "content": user_content}],
            expected_output_type=output_type,
            idempotency_key=idem, pipeline_stage="wiki_compile",
        )
        if structured:
            if not isinstance(result, dict):
                raise ValueError("页型正文输出必须是 JSON 对象")
            return result, supplied_ids
        return str(result), supplied_ids

    @staticmethod
    def _writing_context(clusters: list[Cluster], units: dict, per_cluster: int,
                         budget: int) -> tuple[str, list[str]]:
        """Sample cluster members in stable order and return the exact IDs in the prompt."""
        samples = [[rid for rid in cluster.member_ids if rid in units][:per_cluster] for cluster in clusters]
        blocks, ids = [], []
        included: set[str] = set()
        for index in range(per_cluster):
            for group in samples:
                if index >= len(group) or group[index] in included:
                    continue
                rid = group[index]
                heading = f"[[src:{rid}]]\n"
                room = budget - len(heading) - (2 if blocks else 0)
                if room <= 0:
                    return "\n\n".join(blocks), ids
                snippet = str(units[rid].get("content_text") or "")[:min(room, UNIT_INPUT_CHARS)]
                blocks.append(heading + snippet)
                ids.append(rid)
                included.add(rid)
                budget = room - len(snippet)
        return "\n\n".join(blocks), ids

    async def _is_writing(self, batch_id: str) -> bool:
        row = await self._inputs.batch_state(batch_id)
        return bool(row and (row.get("details") or {}).get("state") == "writing")

    async def _quality_llm(
        self, artifact_id: str, written: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """质量 LLM（一次）：全部已写页 {page_key,title,summary} → 矛盾/缺口。
        失败降级为空结果（质量页缺失不阻断整本完结）。"""
        if not written:
            return {"contradictions": [], "gaps": []}
        payload = [
            {"page_key": w["page_key"], "title": w["title"],
             "summary": w.get("summary") or ""}
            for w in written
        ]
        idem = _generation_key(
            "wiki-quality", QUALITY_PROMPT_VERSION, "json_object", payload)
        try:
            raw = await self._generate(
                artifact_id,
                [{"role": "system", "content": QUALITY_SYSTEM},
                 {"role": "user",
                  "content": "已写页清单：\n"
                  + "\n".join(
                      f"- {w['page_key']}｜{w['title']}｜{w.get('summary')}"
                      for w in payload)}],
                expected_output_type="json_object",
                idempotency_key=idem, pipeline_stage="wiki_compile",
            )
        except Exception:  # noqa: BLE001
            logger.exception(
                "wiki 质量审校调用失败（降级为空，不阻断完结）artifact=%s",
                artifact_id)
            return {"contradictions": [], "gaps": []}
        if not isinstance(raw, dict):
            return {"contradictions": [], "gaps": []}
        return {
            "contradictions": raw.get("contradictions")
            if isinstance(raw.get("contradictions"), list) else [],
            "gaps": raw.get("gaps")
            if isinstance(raw.get("gaps"), list) else [],
        }

    # ------------------------------------------------------ 内部共用

    async def _generate(self, artifact_id: str, messages: list[dict[str, str]],
                        **kwargs: Any) -> Any:
        """从制品权威记录取域；逐调用传入，禁止修改共享客户端的默认域。"""
        artifact = await self._wiki._artifacts._db.get_artifact(artifact_id)
        domain = str((artifact or {}).get("domain_id") or "").strip()
        if not domain:
            raise WikiError("compile_domain_missing")
        original_key = kwargs["idempotency_key"]
        kwargs["idempotency_key"] = _generation_key(
            original_key.split(":", 1)[0], "wiki-domain-1",
            kwargs["expected_output_type"],
            {"knowledge_domain": domain, "generation_key": original_key},
        )
        started = time.monotonic()
        key = kwargs["idempotency_key"]
        logger.info("wiki 模型调用开始 artifact=%s domain=%s generation_key=%s",
                    artifact_id, domain, key)
        try:
            result = await asyncio.to_thread(
                self._gen.execute, messages, knowledge_domain=domain, **kwargs)
        except Exception as exc:
            logger.exception(
                "wiki 模型调用失败 artifact=%s domain=%s generation_key=%s "
                "elapsed_ms=%.1f error_type=%s reason=%s",
                artifact_id, domain, key, (time.monotonic() - started) * 1000,
                type(exc).__name__, exc)
            raise
        logger.info(
            "wiki 模型调用完成 artifact=%s domain=%s generation_key=%s elapsed_ms=%.1f",
            artifact_id, domain, key, (time.monotonic() - started) * 1000)
        return result

    async def _gate(
        self, user: dict[str, Any], artifact_id: str,
        expected_updated_at: Any = None,
    ) -> dict[str, Any]:
        """ROLE_DESIGN + 可选新鲜度前置（复用 WikiService 持有的
        ArtifactService——本服务不另建权限面；status 也是 design-only：编译
        过程含未发布内容）。"""
        artifact, _ = await self._wiki._artifacts._assert_role(
            user, artifact_id, *ROLE_DESIGN)
        if expected_updated_at is not None:
            _check_freshness(artifact, expected_updated_at)
        return artifact

    def _spawn(self, artifact_id: str, coro: Any) -> None:
        """后台任务簿记：强引用集（事件循环对 Task 只持弱引用——照批次2
        _spawn_embed 模式；done 回调释放引用）。防重入由守卫事务权威承担。"""
        task = asyncio.create_task(coro)
        _COMPILE_TASKS.add(task)
        task.add_done_callback(_COMPILE_TASKS.discard)

    @staticmethod
    def _pop_cache_if_mine(artifact_id: str, batch_id: str) -> None:
        """释放 _PREPARE_CACHE（带归属判断，审查 F1）：缓存条目携带 batch_id
        ——仅当仍是本批的缓存才 pop；新一轮 prepare 已覆盖时（僵尸任务退出
        路径）不动新轮的账。"""
        cached = _PREPARE_CACHE.get(artifact_id)
        if cached is not None and cached.batch_id == batch_id:
            _PREPARE_CACHE.pop(artifact_id, None)

    async def _fail(
        self, batch_id: str, error: str, guard: tuple[str, ...],
    ) -> None:
        """守卫写 state=failed+error（决策1：state 不在守卫白名单——已被
        cancel 抢先——则不覆写）。"""
        try:
            await self._inputs.update_batch_details(
                batch_id, {"state": "failed", "error": error[:300]},
                guard_states=list(guard))
        except Exception:  # noqa: BLE001
            logger.exception(
                "wiki 编译 failed 态落账失败 batch=%s", batch_id)
