"""Wiki 编译管线确定性加工函数（63号批次3 Task 3）—— 目录形状/页展开/
provenance 分组/引用校验 flags/专页模板生成/发布校验。纯代码无 LLM（§4.4
铁律：LLM 只复核，存在性与密度是确定性检查）；服务主文件 800 行铁律拆出。

`validate_pages_for_publish` 是批次3 决策7 的发布校验导出（wiki_compile_
service 转出、WikiLifecycle.publish 复用——仅 kind=wiki 走该路径）。
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from knowledge_mining.mining.kb.db_wiki import WikiError, normalize_page_key
from knowledge_mining.mining.kb.wiki_markdown import wiki_references
from knowledge_mining.mining.kb.wiki_validation import (
    density_streak, wiki_diagnostic_messages,
)

logger = logging.getLogger(__name__)

#: 专页数量上限（术语 30 / 待解 20——超出截断记 stats）。
GLOSSARY_CAP = 30
OPEN_QUESTION_CAP = 20

def extract_src_refs(body_md: str) -> list[str]:
    return list(dict.fromkeys(
        target[4:].strip() for target, _, _ in wiki_references(body_md)
        if target.startswith("src:")
    ))


def toc_validation_error(obj: Any) -> str | None:
    """返回目录结构错误的字段路径，不记录模型输出全文。"""
    if not isinstance(obj, dict):
        return "root: expected object"
    toc = obj.get("toc")
    if not isinstance(toc, list) or not toc:
        return "toc: expected non-empty list"
    for i, sec in enumerate(toc):
        path = f"toc[{i}]"
        if not isinstance(sec, dict):
            return f"{path}: expected object"
        if not str(sec.get("section_title") or "").strip():
            return f"{path}.section_title: required"
        hints = sec.get("page_hints")
        if not isinstance(hints, list):
            return f"{path}.page_hints: expected list"
        for j, hint in enumerate(hints):
            hint_path = f"{path}.page_hints[{j}]"
            if not isinstance(hint, dict):
                return f"{hint_path}: expected object"
            if not str(hint.get("title") or "").strip():
                return f"{hint_path}.title: required"
    return None


def normalize_toc(obj: Any) -> dict[str, Any] | None:
    """LLM 输出 / 用户编辑版 toc 的形状归一：``{"toc": [{section_title,
    page_hints: [{title, cluster_ids, page_type}]}], "glossary": [...],
    "open_questions": [...]}``；任一刚性形状不符 → None（调用方走重试/422）。
    page_type 恒收窄 topic（目录页提示不支持专页类型——专页由质量步生成）。"""
    if toc_validation_error(obj) is not None:
        return None
    sections: list[dict[str, Any]] = []
    for sec in obj["toc"]:
        title = str(sec.get("section_title") or "").strip()
        pages: list[dict[str, Any]] = []
        for hint in sec["page_hints"]:
            page_title = str(hint.get("title") or "").strip()
            cids = hint.get("cluster_ids")
            if not isinstance(cids, list):
                cids = []
            pages.append({
                "title": page_title,
                "cluster_ids": [str(c) for c in cids],
                "page_type": "topic",
            })
        sections.append({"section_title": title, "page_hints": pages})

    def _entries(raw: Any, keys: tuple[str, ...]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if isinstance(raw, list):
            for item in raw:
                if not isinstance(item, dict):
                    continue
                entry = {k: str(item.get(k) or "").strip() for k in keys}
                if any(entry.values()):
                    out.append(entry)
        return out

    return {
        "toc": sections,
        "glossary": _entries(obj.get("glossary"),
                             ("term", "definition_hint")),
        "open_questions": _entries(obj.get("open_questions"),
                                   ("question", "why")),
    }


def toc_page_count(toc: list[Any]) -> int:
    """目录展开页数（Σ各节 page_hints）。"""
    return sum(len(s.get("page_hints") or []) for s in toc
               if isinstance(s, dict))


def expand_toc_pages(toc: list[Any]) -> list[dict[str, Any]]:
    """目录 → 待写页清单：{title, page_type, cluster_ids, ordinal=节序*1000+
    页序}（文档序）。基数 1000（审查 Minor）：100 基数下节内第 100 页起与
    下一节首页撞 ordinal；页 cap MAX_PAGES=200 < 1000，1000 基数内不撞。"""
    pages: list[dict[str, Any]] = []
    for si, sec in enumerate(toc):
        if not isinstance(sec, dict):
            continue
        for pi, hint in enumerate(sec.get("page_hints") or []):
            if not isinstance(hint, dict):
                continue
            pages.append({
                "title": str(hint.get("title") or "").strip(),
                "page_type": str(hint.get("page_type") or "topic"),
                "cluster_ids": [str(c) for c in (hint.get("cluster_ids")
                                                 or [])],
                "ordinal": (si + 1) * 1000 + (pi + 1),
            })
    return pages


def toc_digest_text(toc: list[Any]) -> str:
    """全局目录文本（页写作 system 上下文——每页带全书目录，LLM-Wiki 口径）。"""
    lines: list[str] = []
    for si, sec in enumerate(toc, 1):
        if not isinstance(sec, dict):
            continue
        lines.append(f"{si}. {sec.get('section_title', '')}")
        for pi, hint in enumerate(sec.get("page_hints") or [], 1):
            title = str((hint or {}).get("title") or "")
            try:
                key = normalize_page_key(title)
            except WikiError:
                key = ""
            lines.append(f"   {si}.{pi} {title}（key: {key}）")
    return "\n".join(lines)


def blockquote_of(body_md: str) -> str:
    """正文首个 blockquote 行 → 摘要句（质量 LLM 输入；缺省空串）。"""
    for line in (body_md or "").split("\n"):
        stripped = line.strip()
        if stripped.startswith(">"):
            return stripped.lstrip(">").strip()
        if stripped and not stripped.startswith("#"):
            break
    return ""


def group_provenance(
    cited_ids: list[str], member_units: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """cited_ids 按 (kb_id, snapshot_id) 分组（决策6 多源形状：簇可横跨多
    KB，representation_id 全局 PK 归属无歧义）。组内 unit_ids 保序去重；
    条目按 (kb_id, snapshot_id) 排序稳定。member_units: rid → {kb_id,
    snapshot_id}。"""
    groups: dict[tuple[str, str], list[str]] = {}
    for rid in cited_ids:
        unit = member_units.get(rid)
        if unit is None:
            continue
        key = (str(unit.get("kb_id") or ""),
               str(unit.get("snapshot_id") or ""))
        bucket = groups.setdefault(key, [])
        if rid not in bucket:
            bucket.append(rid)
    return [
        {"kb_id": kb, "snapshot_id": snap, "unit_ids": ids}
        for (kb, snap), ids in sorted(groups.items())
    ]


def merge_provenance(entries: list[Any]) -> list[dict[str, Any]]:
    """多条 provenance 并集（矛盾页=双方来源页 provenance 合并；同 (kb,snap)
    合并 unit_ids 保序去重）。"""
    collected: dict[tuple[str, str], list[str]] = {}
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        key = (str(entry.get("kb_id") or ""),
               str(entry.get("snapshot_id") or ""))
        bucket = collected.setdefault(key, [])
        for uid in entry.get("unit_ids") or []:
            uid = str(uid)
            if uid not in bucket:
                bucket.append(uid)
    return [
        {"kb_id": kb, "snapshot_id": snap, "unit_ids": ids}
        for (kb, snap), ids in sorted(collected.items())
    ]


def page_flags(
    page_type: str, provenance: list[Any], body_md: str,
    valid_unit_ids: set[str],
) -> dict[str, Any]:
    """页级引用校验三件（§4.4，确定性代码非 LLM）→ flags：
    provenance 空（仅 topic 计）→ provenance_missing；行内 src ∉ valid_unit_ids
    → dangling_refs=[...]；连续 ≥3 事实句无引用 → density_warning。

    悬空口径分层（审查 F3+Minor，三处有意不同）：**编译期（本函数）=
    页簇成员并集**（调用方传 member_ids——与 provenance 记账同口径，跨簇引用
    编译期即捕获，「编译干净发布却 blocking」的接缝消除）；**发布期
    （validate_pages_for_publish）= rev0 provenance unit_ids 并集**（宽——
    发布时已拿不到编译语料/簇账，rev0 内证有据即放行，err-safe 方向为放行）。"""
    flags: dict[str, Any] = {}
    if page_type == "topic" and not provenance:
        flags["provenance_missing"] = True
    dangling = [r for r in extract_src_refs(body_md)
                if r not in valid_unit_ids]
    if dangling:
        flags["dangling_refs"] = dangling
    if density_streak(body_md):
        flags["density_warning"] = True
    return flags


def constraint_text(broken_edges: list[dict[str, Any]]) -> str:
    """批间约束文本（前批断链清单注入后批——LLM-Wiki 五段生命周期 MVP 版）。"""
    if not broken_edges:
        return ""
    lines = [
        f"- [[{e.get('to_page')}]]（来自页 {e.get('from_page')}）当前是断链，"
        "如需相关页面引用请改用页键清单中的键"
        for e in broken_edges[:50]
    ]
    return "\n".join(lines)


def tags_from_label(label: str, fallback: str) -> list[str]:
    """heuristic_label（'词1/词2/词3｜摘要'）→ tags（前 3 词；无词回退标题）。"""
    head = str(label or "").split("｜")[0]
    tags = [t for t in head.split("/") if t.strip()]
    if not tags:
        tags = [fallback[:20]]
    return tags[:3]


# ------------------------------------------------- 决策7：发布校验（导出）

async def validate_pages_for_publish(
    wdb: Any, artifact_id: str,
) -> tuple[list[str], list[str]]:
    """Present the shared publication diagnostics in the legacy string format."""
    issues = await wdb.draft_diagnostics(artifact_id)
    return wiki_diagnostic_messages(issues, "error"), wiki_diagnostic_messages(issues, "warning")


# ------------------------------------------------- 页写与专页生成（模板）

#: 专页 ordinal 基段（主题页节序*100+页序远小于该值——专页排全书尾部）。
_ORDINAL_CONTRADICTION = 910000
_ORDINAL_OPEN_QUESTION = 920000
_ORDINAL_GLOSSARY = 930000

_READ_BASELINE = object()
PageStager = Callable[[dict[str, Any]], Awaitable[str]]


async def write_machine_page(
    wdb: Any, artifact_id: str, *, page_key: str, title: str,
    page_type: str, frontmatter: dict[str, Any], body_md: str,
    provenance: list[Any], flags: dict[str, Any], ordinal: int, user: str,
    preserve_existing: bool = False,
    compile_batch_id: str | None = None,
    baseline: Any = _READ_BASELINE,
    stage_page: PageStager | None = None,
) -> str:
    """保留同键人工页，暂存已有机器页的编译建议，新页直接写入草稿。"""
    if stage_page is not None:
        return await stage_page({
            "page_key": page_key, "title": title, "page_type": page_type, "frontmatter": frontmatter,
            "body_md": body_md, "provenance": provenance, "flags": flags, "ordinal": ordinal,
        })
    existing = await wdb.get_page(artifact_id, 0, page_key) if baseline is _READ_BASELINE else baseline
    if existing is not None and str(existing.get("origin") or "") == "manual":
        return "conflict"
    if existing is not None and compile_batch_id is not None:
        return await wdb.stage_page_candidate(artifact_id, compile_batch_id, page_key, existing["updated_at"], {
            "title": title, "page_type": page_type, "frontmatter": frontmatter,
            "body_md": body_md, "provenance": provenance, "flags": flags,
        })
    if preserve_existing and existing is not None:
        return "reused"
    options = {"insert_only": True} if preserve_existing or compile_batch_id is not None else {}
    if compile_batch_id is not None:
        options["compile_batch_id"] = compile_batch_id
    try:
        await wdb.upsert_page(
            artifact_id, page_key=page_key, title=title,
            page_type=page_type, frontmatter=frontmatter,
            body_md=body_md, provenance=provenance, flags=flags,
            ordinal=ordinal, origin="machine", updated_by=user,
            expected_updated_at=None, **options,
        )
    except WikiError as exc:
        if (preserve_existing or compile_batch_id is not None) and exc.code == "stale_artifact":
            return "conflict"
        raise
    return "written"


async def write_derived_pages(
    wdb: Any, artifact_id: str, user: str, quality: dict[str, Any],
    glossary: list[dict[str, Any]],
    open_questions: list[dict[str, Any]],
    provenance_by_key: dict[str, list[Any]],
    written: list[dict[str, Any]], *, preserve_existing: bool = False,
    glossary_limit: int = GLOSSARY_CAP, question_limit: int = OPEN_QUESTION_CAP,
    compile_batch_id: str | None = None,
    stage_page: PageStager | None = None,
) -> dict[str, Any]:
    """专页生成（代码模板非逐页 LLM）：contradiction（质量步）/open_question
    （质量缺口+prepare 问题合并，cap 20）/glossary（prepare 术语表，cap 30）。
    全部过 origin 保护；返回 stats 增量（专页计数与截断账）。

    contradiction 的 claim 页键必须取自已写页（质量输出悬空条目跳过）；
    open_question 的 question 强制 ？结尾（§4.3 frontmatter 严格口径）。
    """
    written_keys = {w["page_key"] for w in written}
    contradictions = 0
    open_question_pages = 0
    glossary_pages = 0
    conflicts_note: list[str] = []   # 专页撞 manual 键跳过（计数不阻断）
    question_conflicts = 0
    glossary_conflicts = 0
    candidate_count = 0
    candidate_failures = []

    for entry in quality.get("contradictions") or []:
        if not isinstance(entry, dict):
            continue
        key_a = str(entry.get("page_a") or "")
        key_b = str(entry.get("page_b") or "")
        claim_a = str(entry.get("claim_a") or "").strip()
        claim_b = str(entry.get("claim_b") or "").strip()
        if key_a not in written_keys or key_b not in written_keys:
            continue
        if not claim_a or not claim_b:
            continue
        severity = str(entry.get("severity") or "medium")
        if severity not in ("low", "medium", "high"):
            severity = "medium"
        title = f"矛盾-{key_a}-与-{key_b}"
        body = (
            f"# {title}\n\n> 跨页矛盾记录：{key_a} 与 {key_b} 对同一主题"
            "给出不一致主张。\n\n## 双方主张\n"
            f"- {key_a} 主张：{claim_a}\n- {key_b} 主张：{claim_b}\n\n"
            "## 分析\n（待人工分析）\n\n## 裁决\n（待人工裁决）"
        )
        outcome = await write_machine_page(
            wdb, artifact_id, page_key=normalize_page_key(title),
            title=title, page_type="contradiction",
            frontmatter={
                "type": "contradiction", "aliases": [title],
                "claim_a": claim_a, "claim_b": claim_b,
                "source_a": key_a, "source_b": key_b,
                "severity": severity,
            },
            body_md=body,
            provenance=merge_provenance(
                list(provenance_by_key.get(key_a) or [])
                + list(provenance_by_key.get(key_b) or [])),
            flags={}, ordinal=_ORDINAL_CONTRADICTION + contradictions,
            user=user, preserve_existing=preserve_existing, compile_batch_id=compile_batch_id, stage_page=stage_page,
        )
        if outcome == "written":
            contradictions += 1
        elif outcome == "conflict":
            conflicts_note.append(title)
        elif outcome == "candidate":
            candidate_count += 1
        elif outcome == "candidate_too_large":
            candidate_failures.append(title)

    # 待解页：质量缺口在前 + prepare 开放问题在后，cap 合计 20
    merged_questions: list[dict[str, str]] = []
    for gap in quality.get("gaps") or []:
        if isinstance(gap, dict) and str(gap.get("question") or "").strip():
            merged_questions.append({
                "question": str(gap.get("question")).strip(),
                "context": str(gap.get("context") or "").strip(),
            })
    for item in open_questions:
        question = str(item.get("question") or "").strip()
        if question:
            merged_questions.append({
                "question": question,
                "context": str(item.get("why") or "").strip(),
            })
    questions_dropped = max(0, len(merged_questions) - question_limit)
    for item in merged_questions[:question_limit]:
        question = item["question"]
        if not question.rstrip().endswith(("?", "？")):
            question = question.rstrip() + "？"
        title = f"待解-{question}"
        body = (
            f"# {title}\n\n> 开放问题：{question}\n\n## 问题\n{question}\n"
            f"\n## 上下文\n{item['context'] or '（编译管线提出）'}\n\n"
            "## 建议补材\n（待人工补充建议来源）"
        )
        outcome = await write_machine_page(
            wdb, artifact_id, page_key=normalize_page_key(title),
            title=title, page_type="open_question",
            frontmatter={
                "type": "open_question", "aliases": [title],
                "question": question, "priority": "medium",
                "suggested_sources": [],
            },
            body_md=body, provenance=[], flags={},
            ordinal=_ORDINAL_OPEN_QUESTION + open_question_pages, user=user,
            preserve_existing=preserve_existing, compile_batch_id=compile_batch_id, stage_page=stage_page,
        )
        if outcome == "written":
            open_question_pages += 1
        elif outcome == "conflict":
            conflicts_note.append(title)
            question_conflicts += 1
        elif outcome == "candidate":
            candidate_count += 1
        elif outcome == "candidate_too_large":
            candidate_failures.append(title)

    # 术语页：prepare 术语表逐条，cap 30
    valid_glossary = [item for item in glossary if str(item.get("term") or "").strip()]
    glossary_dropped = max(0, len(valid_glossary) - glossary_limit)
    for item in valid_glossary[:glossary_limit]:
        term = str(item.get("term") or "").strip()
        hint = str(item.get("definition_hint") or "").strip()
        title = f"术语-{term}"
        body = (
            f"# {title}\n\n> 术语定义：{term}。\n\n## 定义\n"
            f"{hint or '（待人工补充定义）'}\n\n## 用法\n（待人工补充）"
            "\n\n## 来源\n本词条由编译管线生成（definition_source=compile）。"
        )
        outcome = await write_machine_page(
            wdb, artifact_id, page_key=normalize_page_key(title),
            title=title, page_type="glossary",
            frontmatter={
                "type": "glossary", "aliases": [title, term],
                "term": term, "definition_source": "compile",
            },
            body_md=body, provenance=[], flags={},
            ordinal=_ORDINAL_GLOSSARY + glossary_pages, user=user,
            preserve_existing=preserve_existing, compile_batch_id=compile_batch_id, stage_page=stage_page,
        )
        if outcome == "written":
            glossary_pages += 1
        elif outcome == "conflict":
            conflicts_note.append(title)
            glossary_conflicts += 1
        elif outcome == "candidate":
            candidate_count += 1
        elif outcome == "candidate_too_large":
            candidate_failures.append(title)

    if conflicts_note:
        logger.info("wiki 专页撞 manual 键跳过 artifact=%s pages=%s",
                    artifact_id, conflicts_note)
    return {
        "contradiction_pages": contradictions,
        "open_question_pages": open_question_pages,
        "open_questions_dropped": questions_dropped,
        "glossary_pages": glossary_pages,
        "glossary_dropped": glossary_dropped,
        "glossary_limit": glossary_limit,
        "open_question_limit": question_limit,
        "glossary_conflicts": glossary_conflicts,
        "open_question_conflicts": question_conflicts,
        "special_page_candidates": candidate_count,
        "special_page_candidate_failures": candidate_failures,
        "special_page_conflicts": conflicts_note,
    }
