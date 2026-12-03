"""Prepare, validate and expand a directory candidate for one compile batch."""
from __future__ import annotations

from typing import Any

from knowledge_mining.mining.kb.db_wiki import WikiError, normalize_page_key
from knowledge_mining.mining.kb.wiki_toc import legacy_sections, legacy_tree, validate_tree, walk_pages

from .wiki_compile_pages import normalize_toc
from .wiki_compile_prompts import MAX_PAGES


SPECIAL_TYPES = {"glossary", "open_question", "contradiction"}


def model_candidate(raw: Any, cluster_ids: set[str], page_types: list[str]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    toc = raw.get("toc")
    if isinstance(toc, list):
        parsed = normalize_toc(raw)
        if parsed is None:
            return None
        candidate = legacy_tree(parsed["toc"], candidate=True)
    else:
        try:
            candidate = validate_tree(toc, candidate=True, assign_ids=True)
        except ValueError:
            return None
        parsed = normalize_toc({**raw, "toc": [{"section_title": "目录", "page_hints": []}]})
    pages = list(walk_pages(candidate["nodes"]))
    if not pages or any(not page["title"] for page in pages):
        return None
    for page in pages:
        page.pop("page_key", None)
        page.pop("create_new", None)
        page["cluster_ids"] = [cid for cid in page["cluster_ids"] if cid in cluster_ids]
        if page["page_type"] not in page_types:
            page["page_type"] = page_types[0] if page_types else ""
    return {**parsed, "toc": legacy_sections(candidate["nodes"], candidate=True),
            "toc_candidate": candidate}


def validate_candidate(value: Any, details: dict[str, Any], *, confirm: bool,
                       manifest: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        candidate = validate_tree(value, candidate=True)
    except ValueError as exc:
        raise WikiError(f"invalid_toc_shape:{exc}") from None
    pages = list(walk_pages(candidate["nodes"]))
    if len(pages) > MAX_PAGES:
        raise WikiError("too_many_pages")
    if confirm and not pages:
        raise WikiError("invalid_toc")
    clusters = {c["cluster_id"] for c in details.get("toc_clusters", [])}
    types = set(details.get("toc_page_types", []))
    existing = {p["page_key"]: p for p in manifest}
    titles = {p["title"] for p in manifest}
    reserved = set(existing)
    for page in pages:
        if page["page_type"] not in types:
            raise WikiError(f"invalid_toc_shape:页型不可用于普通待写页：{page['page_type']}")
        if any(cid not in clusters for cid in page["cluster_ids"]):
            raise WikiError(f"invalid_toc_shape:页面「{page['title']}」引用了未纳入本批目录的素材簇")
        if key := page.get("page_key"):
            target = existing.get(key)
            if target is None or target["page_type"] in SPECIAL_TYPES:
                raise WikiError(f"invalid_toc_shape:「{page['title']}」关联的已有页面不可用，请重新选择")
        if confirm and (not page["title"] or not page["cluster_ids"]):
            raise WikiError(f"invalid_toc_shape:请为「{page['title'] or '未命名页面'}」填写标题并选择素材簇")
        if confirm and not key:
            base = normalize_page_key(page["title"])
            if not page.get("create_new") and (base in reserved or page["title"] in titles):
                message = f"「{page['title']}」与已有页面或同批页面重名，请关联已有页面或选择「新建页面」"
                raise WikiError(f"invalid_toc_shape:{message}", diagnostics=[{
                    "code": "wiki_toc_target_required", "severity": "error", "message": message,
                    "node_id": page["node_id"],
                }])
            reserved.add(base)
    return candidate


def match_existing(candidate: dict[str, Any], manifest: list[dict[str, Any]]) -> None:
    by_title: dict[tuple[str, str], list[str]] = {}
    for row in manifest:
        by_title.setdefault((row["title"], row["page_type"]), []).append(row["page_key"])
    taken = {page["page_key"] for page in walk_pages(candidate["nodes"]) if "page_key" in page}
    for page in walk_pages(candidate["nodes"]):
        if page.get("page_key") or page.get("create_new"):
            continue
        matches = by_title.get((page["title"], page["page_type"]), [])
        if len(matches) == 1 and (key := matches[0]) not in taken:
            page["page_key"] = key
            taken.add(key)


def allocate_keys(candidate: dict[str, Any], manifest: list[dict[str, Any]]) -> None:
    taken = {row["page_key"] for row in manifest}
    pages = list(walk_pages(candidate["nodes"]))
    taken.update(p["page_key"] for p in pages if "page_key" in p)
    for page in pages:
        if "page_key" in page:
            continue
        page.pop("create_new", None)
        base = normalize_page_key(page["title"])
        key = base
        index = 2
        while key in taken:
            key = f"{base}-{index}"
            index += 1
        page["page_key"] = key
        taken.add(key)


def expand_candidate(candidate: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    pages: list[dict[str, Any]] = []
    lines: list[str] = []

    def visit(nodes: list[dict[str, Any]], depth: int) -> None:
        for item in nodes:
            prefix = "  " * depth + "- " + item["title"]
            if item["type"] == "group":
                lines.append(prefix)
                visit(item["children"], depth + 1)
            else:
                pages.append({**item, "ordinal": 1001 + len(pages)})
                lines.append(f"{prefix}（key: {item['page_key']}）")

    visit(candidate["nodes"], 0)
    return pages, "\n".join(lines)
