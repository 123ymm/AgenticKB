"""Wiki draft directory storage and publish-time resolution against a page manifest."""
from __future__ import annotations

from typing import Any

from .db_wiki import WikiError, _json
from .wiki_toc import legacy_sections, legacy_tree, node_id, tree, validate_tree, walk_pages

#: 专页固定节：ordinal 基段 [base, base+10000) → 节名（输出序即此序）。
_SPECIAL_BASES: tuple[tuple[int, str], ...] = (
    (910000, "矛盾对照"),
    (920000, "开放问题"),
    (930000, "术语表"),
)

#: 有 toc 行时未收录页的尾部追加节名（固定，warnings 记 appended 键）。
_TAIL_SECTION_TITLE = "其他"

#: 无 toc 行派生时 origin=manual 且不在专页段的页归此节。
_MANUAL_SECTION_TITLE = "手工页"


def validate_toc(toc: Any) -> dict[str, Any]:
    """toc 形态校验 + 归一（畸形 → ValueError，路由层映射 422 带具体细节）：
    必须是含 sections 列表的 dict；每节 {section_title: str, page_keys:
    [str, ...]}（元素无嵌套畸形）；页键全局唯一（跨节重复也是畸形——页
    归属唯一）。归一形态只保留两个契约键（多余键不落库）。"""
    if not isinstance(toc, dict):
        raise ValueError("toc must be an object with a 'sections' list")
    if "format_version" in toc or "nodes" in toc:
        return validate_tree(toc)
    sections = toc.get("sections")
    if not isinstance(sections, list):
        raise ValueError("toc.sections must be a list")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, sec in enumerate(sections):
        if not isinstance(sec, dict):
            raise ValueError(f"toc.sections[{i}] must be an object")
        title = sec.get("section_title")
        if not isinstance(title, str):
            raise ValueError(
                f"toc.sections[{i}].section_title must be a string")
        keys = sec.get("page_keys")
        if not isinstance(keys, list):
            raise ValueError(
                f"toc.sections[{i}].page_keys must be a list of strings")
        for key in keys:
            if not isinstance(key, str) or not key:
                raise ValueError(
                    f"toc.sections[{i}].page_keys entries must be"
                    " non-empty strings")
            if key in seen:
                raise ValueError(f"duplicate page_key in toc: {key}")
            seen.add(key)
        normalized.append({"section_title": title, "page_keys": list(keys)})
    return {"sections": normalized}


def toc_view(value: Any) -> dict[str, Any]:
    toc = validate_toc(value or {"sections": []})
    if "nodes" in toc:
        return {**toc, "sections": legacy_sections(toc["nodes"])}
    return {**legacy_tree(toc["sections"]), **toc}


def toc_page_keys(value: dict[str, Any]) -> set[str]:
    return {page["page_key"] for page in walk_pages(toc_view(value)["nodes"])}


async def get_draft_toc(conn: Any, artifact_id: str) -> dict[str, Any] | None:
    """读草稿目录行；无行（未知 artifact / 从未编辑过目录）→ None。"""
    cur = await conn.execute(
        """SELECT artifact_id, toc, updated_at, updated_by
           FROM kb_wiki_tocs WHERE artifact_id = %s""",
        (artifact_id,),
    )
    row = await cur.fetchone()
    return dict(row) if row else None


async def upsert_draft_toc(
    conn: Any, artifact_id: str, toc: Any, updated_by: str = "",
    expected_updated_at: Any = None,
    require_token_if_exists: bool = False,
) -> dict[str, Any]:
    """写草稿目录行（单事务：FOR UPDATE 锁行 → 令牌比对 → UPSERT）。

    乐观锁对象是**本行** updated_at（行不存在时首次写入跳过锁检查）；失配
    WikiError("stale_artifact")——两 editor 并发改目录不静默互相覆盖。

    require_token_if_exists=True（Task 1.4 质量审查 I-1）：行已存在时
    expected_updated_at **必传**——缺令牌在锁内判 409，消除 service 层预检
    （独立连接）与 FOR UPDATE 非同事务的 TOCTOU 窗口（并发首写：后到者
    预检时行不存在而放行，锁内行已被先到者插入 → 不再静默覆盖）。调用方：
    人工 PUT（wiki_service.save_toc）传 True；编译 completed 钩子整体替换
    首落走默认 False（编译器重编译语义，expected=None 跳锁）。返回完整行
    （toc 为归一形态，updated_at 是下次编辑的新令牌）。"""
    normalized = validate_toc(toc)
    async with conn.transaction():
        cur = await conn.execute(
            "SELECT updated_at FROM kb_wiki_tocs"
            " WHERE artifact_id = %s FOR UPDATE",
            (artifact_id,),
        )
        row = await cur.fetchone()
        if row is not None:
            if require_token_if_exists and expected_updated_at is None:
                raise WikiError("stale_artifact")
            if expected_updated_at is not None \
                    and row["updated_at"] != expected_updated_at:
                raise WikiError("stale_artifact")
        cur = await conn.execute(
            """INSERT INTO kb_wiki_tocs (artifact_id, toc, updated_at, updated_by)
               VALUES (%s, %s::jsonb, now(), %s)
               ON CONFLICT (artifact_id) DO UPDATE SET
                   toc = EXCLUDED.toc,
                   updated_at = now(),
                   updated_by = EXCLUDED.updated_by
               RETURNING artifact_id, toc, updated_at, updated_by""",
            (artifact_id, _json(normalized), updated_by),
        )
        return dict(await cur.fetchone())  # type: ignore[arg-type]


def _derive_toc_from_manifest(
    page_manifest: list[dict[str, Any]],
    section_titles: list[str] | None = None,
) -> dict:
    """按 ordinal 派生 page_key 级目录：机器页 ordinal//1000-1 为节索引
    （页序=manifest 序即 ordinal 升序）；专页按 910000/920000/930000 基段
    归固定节；origin=manual 且不在专页段 → 「手工页」节。节输出序：机器
    节升序 → 三专页固定序 → 手工页（空节无信息量故不出现）。

    机器节名：section_titles[idx]（按节序对齐——expand_toc_pages 的
    ordinal 编码 (si+1)*1000+(pi+1) 使 idx 恒等于确认 toc 节序 si）；缺
    参 / 越界 / 空串回落 f"第{idx+1}节"（发布派生兜底不传参=原语义）。"""
    machine: dict[int, list[str]] = {}
    special: dict[str, list[str]] = {name: [] for _, name in _SPECIAL_BASES}
    manual: list[str] = []
    for page in page_manifest:
        key = str(page["page_key"])
        ordinal = int(page.get("ordinal") or 0)
        matched = None
        for base, name in _SPECIAL_BASES:
            if base <= ordinal < base + 10000:
                matched = name
                break
        if matched is not None:
            special[matched].append(key)
        elif str(page.get("origin") or "") == "manual":
            manual.append(key)
        else:
            machine.setdefault(ordinal // 1000 - 1, []).append(key)
    sections: list[dict[str, Any]] = []
    for idx, keys in sorted(machine.items()):
        title = ""
        if section_titles and 0 <= idx < len(section_titles):
            title = str(section_titles[idx]).strip()
        sections.append({
            "section_title": title or f"第{idx + 1}节",
            "page_keys": keys,
        })
    sections.extend(
        {"section_title": name, "page_keys": keys}
        for name, keys in special.items() if keys
    )
    if manual:
        sections.append(
            {"section_title": _MANUAL_SECTION_TITLE, "page_keys": manual})
    return {"sections": sections}


def derive_compile_toc(
    page_manifest: list[dict[str, Any]],
    confirmed_toc: list[Any],
) -> dict[str, Any]:
    """编译 completed 钩子的目录首落派生（66号批次1 Task 1.3）：机器节名
    按确认 toc（batches.details["toc"]）的 section_title **节序对齐**，缺
    失/空节名回落「第N节」；专页/手工页归节与发布派生兜底同口径（同一
    归节实现——节名映射是两场景唯一差异，别抄一份）。confirmed_toc 形态
    [{section_title, page_hints: [...]}]（normalize_toc 产物）。"""
    titles = [
        str(s.get("section_title") or "").strip()
        for s in (confirmed_toc or []) if isinstance(s, dict)
    ]
    return _derive_toc_from_manifest(page_manifest, section_titles=titles)


def compiled_tree(candidate: dict[str, Any], manifest: list[dict[str, Any]],
                  included: set[str]) -> dict[str, Any]:
    def project(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result = []
        for item in nodes:
            if item["type"] == "group":
                result.append({**item, "children": project(item["children"])})
            elif item["page_key"] in included:
                result.append({key: item[key] for key in ("node_id", "type", "page_key")})
        return result

    result = project(candidate["nodes"])
    sections = _derive_toc_from_manifest(manifest)["sections"]
    special_titles = {title for _, title in _SPECIAL_BASES}
    for group in legacy_tree(sections)["nodes"]:
        if group["title"] in special_titles:
            group["children"] = [p for p in group["children"] if p["page_key"] not in included]
            if group["children"]:
                group["node_id"] = node_id(f"special/{group['title']}")
                for page in group["children"]:
                    page["node_id"] = node_id(f"special/{page['page_key']}")
                result.append(group)
    return resolve_toc_payload(tree(result), manifest)[0]


def rebuilt_tree(candidate: dict[str, Any], manifest: list[dict[str, Any]]) -> dict[str, Any]:
    machine = [page for page in manifest if page["origin"] == "machine"]
    ordinary_keys = {page["page_key"] for page in walk_pages(candidate["nodes"])}
    result = compiled_tree(candidate, machine, ordinary_keys & {page["page_key"] for page in machine})
    manual = [page for page in manifest if page["origin"] == "manual"]
    if manual:
        result["nodes"].append({
            "node_id": node_id("rebuild/manual"),
            "type": "group",
            "title": "人工维护",
            "children": [
                {"node_id": node_id(f"rebuild/manual/{page['page_key']}"),
                 "type": "page", "page_key": page["page_key"]}
                for page in manual
            ],
        })
    return validate_tree(result)


def merge_compiled_tree(current: Any, generated: dict[str, Any]) -> dict[str, Any]:
    """Keep existing page positions and append new pages to their default groups."""
    prior = toc_view(current)["nodes"] if current else []
    if not prior:
        return generated
    current_keys = {page["page_key"] for page in walk_pages(prior)}
    special_ids = {node_id(f"special/{title}"): title for _, title in _SPECIAL_BASES}
    groups = {title: [] for title in (*special_ids.values(), "待归类")}
    legacy_groups = set(special_ids.values()) if "nodes" not in generated else set()
    ids: set[str] = set()
    existing_groups: dict[str, dict[str, Any]] = {}

    def collect(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            ident = node["node_id"]
            ids.add(ident)
            if node["type"] == "group":
                title = special_ids.get(ident, node["title"])
                if title in groups:
                    existing_groups.setdefault(title, node)
                collect(node["children"])

    def assign(nodes: list[dict[str, Any]], group: str = "待归类") -> None:
        for node in nodes:
            if node["type"] == "group":
                title = node["title"]
                assign(node["children"], special_ids.get(node["node_id"], title if title in legacy_groups else group))
            elif node["page_key"] not in current_keys:
                current_keys.add(node["page_key"])
                groups[group].append({**node, "node_id": available_id(node["node_id"])})

    def available_id(ident: str) -> str:
        while ident in ids:
            ident = node_id(ident)
        ids.add(ident)
        return ident

    collect(prior)
    assign(toc_view(generated)["nodes"])
    for title, children in groups.items():
        if children and title not in existing_groups:
            prior.append({"type": "group", "node_id": available_id(node_id(f"special/{title}")),
                          "title": title, "children": children})
        elif children:
            existing_groups[title]["children"].extend(children)
    return tree(prior)


def _resolve_tree(draft: dict[str, Any], keys: list[str]) -> tuple[dict[str, Any], list[str]]:
    existing = set(keys)
    covered: set[str] = set()
    ids: set[str] = set()
    dropped = []

    def prune(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        kept = []
        for node in nodes:
            ids.add(node["node_id"])
            if node["type"] == "group":
                kept.append({**node, "children": prune(node["children"])})
            elif node["page_key"] in existing:
                covered.add(node["page_key"])
                kept.append(node)
            else:
                dropped.append(node["page_key"])
        return kept

    def fresh_id(path: str) -> str:
        ident = node_id(path)
        while ident in ids:
            ident = node_id(ident)
        ids.add(ident)
        return ident

    nodes = prune(draft["nodes"])
    appended = [key for key in keys if key not in covered]
    if appended:
        nodes.append({"node_id": fresh_id("unassigned"), "type": "group", "title": "待归类",
                      "children": [{"node_id": fresh_id(f"unassigned/{key}"), "type": "page",
                                    "page_key": key} for key in appended]})
    warnings = []
    if dropped:
        warnings.append("toc_dropped_page_keys:" + ",".join(dropped))
    if appended:
        warnings.append("toc_appended_page_keys:" + ",".join(appended))
    return tree(nodes), warnings


def resolve_toc_payload(
    draft_toc: Any, page_manifest: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[str]]:
    """发布目录解析的纯函数体（无 IO）——真 resolve_toc 与测试 fake 的
    publish 共用同一实现（66号批次1 Task 1.4：fake 只剩存储镜像，解析口径
    不再双源）。draft_toc=None（无 toc 行）→ 按 ordinal 派生，无警示。

    窄防御（审查 M-3）：toc 列是 JSONB 无库级形态约束，绕过写路径校验的
    直插脏数据（sections 非 list / 节非 dict / page_keys 非 list）统一
    **视作空**降级处理——发布是关键事务，畸形数据降级为「全页进其他节」
    优于炸发布；写路径（upsert_draft_toc）已有 validate_toc 拦截。"""
    existing_keys = [str(p["page_key"]) for p in page_manifest]
    existing = set(existing_keys)
    if draft_toc is None:
        return _derive_toc_from_manifest(page_manifest), []

    if isinstance(draft_toc, dict) and "nodes" in draft_toc:
        try:
            normalized = validate_tree(draft_toc)
        except ValueError:
            normalized = tree([])
        return _resolve_tree(normalized, existing_keys)

    draft = draft_toc if isinstance(draft_toc, dict) else {}
    sections_in = draft.get("sections")
    if not isinstance(sections_in, list):
        sections_in = []
    sections_out: list[dict[str, Any]] = []
    dropped: list[str] = []
    covered: set[str] = set()
    for sec in sections_in:
        if not isinstance(sec, dict):
            continue
        keys_raw = sec.get("page_keys")
        keys_in = ([str(k) for k in keys_raw]
                   if isinstance(keys_raw, list) else [])
        kept = [k for k in keys_in if k in existing]
        dropped.extend(k for k in keys_in if k not in existing)
        covered.update(kept)
        sections_out.append({
            "section_title": str(sec.get("section_title") or ""),
            "page_keys": kept,
        })
    appended = [k for k in existing_keys if k not in covered]
    if appended:
        sections_out.append(
            {"section_title": _TAIL_SECTION_TITLE, "page_keys": appended})
    warnings: list[str] = []
    if dropped:
        warnings.append("toc_dropped_page_keys:" + ",".join(dropped))
    if appended:
        warnings.append("toc_appended_page_keys:" + ",".join(appended))
    return {"sections": sections_out}, warnings


async def resolve_toc(
    conn: Any, artifact_id: str, page_manifest: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[str], list[dict[str, Any]]]:
    """Use the same directory and diagnostics for preview and authoritative publication."""
    row = await get_draft_toc(conn, artifact_id)
    raw = None if row is None else row["toc"]
    toc, warnings = resolve_toc_payload(raw, page_manifest)
    resolved = toc if "nodes" in toc else legacy_tree(toc["sections"])
    issues: list[dict[str, Any]] = []
    if row is None:
        return resolved, warnings, issues

    manifest = {page["page_key"]: page for page in page_manifest}
    try:
        nodes = toc_view(raw)["nodes"]
    except ValueError:
        # Older malformed section payloads keep their compatibility recovery.
        if isinstance(raw, dict) and ("nodes" in raw or "format_version" in raw):
            issues.append({"code": "toc_invalid_shape", "severity": "error",
                           "message": "草稿目录格式不合法，请核对后重新保存目录。"})
        nodes = []
    directory_pages = {leaf["page_key"]: leaf for leaf in walk_pages(nodes)}
    for key, leaf in directory_pages.items():
        if key not in manifest:
            issues.append({"code": "toc_page_not_found", "severity": "error", "page_key": key,
                           "node_id": leaf["node_id"], "message": f"目录引用了已不存在的页面「{key}」，请移除该节点。"})
    destination = "待归类" if "nodes" in toc else _TAIL_SECTION_TITLE
    for key, page in manifest.items():
        if key not in directory_pages:
            issues.append({"code": "toc_page_unplaced", "severity": "warning", "page_key": key,
                           "page_title": page["title"], "message": f"页面尚未加入目录，发布时将归入「{destination}」。"})
    return resolved, warnings, issues


async def remove_draft_toc_page(conn: Any, artifact_id: str, page_key: str) -> None:
    """Remove the leaf belonging to a page explicitly deleted in the same transaction."""
    row = await get_draft_toc(conn, artifact_id)
    if row is None:
        return
    try:
        nodes = toc_view(row["toc"])["nodes"]
    except ValueError:
        return
    if not any(leaf["page_key"] == page_key for leaf in walk_pages(nodes)):
        return

    def remove(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{**node, "children": remove(node["children"])} if node["type"] == "group" else node
                for node in nodes if node["type"] == "group" or node["page_key"] != page_key]

    await upsert_draft_toc(conn, artifact_id, tree(remove(nodes)), updated_by=row["updated_by"])
