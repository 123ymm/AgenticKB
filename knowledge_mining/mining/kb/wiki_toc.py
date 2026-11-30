"""Canonical Wiki directory trees and adapters for legacy directory readers."""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from uuid import NAMESPACE_URL, uuid5


FORMAT_VERSION = 2
MAX_DEPTH = 24
MAX_NODES = 2000


def tree(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    return {"format_version": FORMAT_VERSION, "nodes": nodes}


def node_id(path: str) -> str:
    return uuid5(NAMESPACE_URL, "agentickb/wiki-toc/" + path).hex


def walk_pages(nodes: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for node in nodes:
        if node["type"] == "group":
            yield from walk_pages(node["children"])
        else:
            yield node


def validate_tree(value: Any, *, candidate: bool = False,
                  assign_ids: bool = False) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("format_version") != FORMAT_VERSION:
        raise ValueError("目录格式必须为版本 2")
    seen_ids: set[str] = set()
    seen_keys: set[str] = set()

    def string(value: Any, label: str, limit: int = 200) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f"{label}必须为非空文本，最多 {limit} 个字符")
        return value.strip()

    def visit(items: Any, path: str, depth: int) -> list[dict[str, Any]]:
        if not isinstance(items, list) or (items and depth > MAX_DEPTH):
            raise ValueError(f"目录节点必须为列表，最多 {MAX_DEPTH} 层")
        result = []
        for index, raw in enumerate(items):
            place = f"{path}/{index}"
            if not isinstance(raw, dict):
                raise ValueError(f"无效目录节点 {place}")
            ident = node_id(place) if assign_ids else string(raw.get("node_id"), "节点 ID")
            if ident in seen_ids or len(seen_ids) >= MAX_NODES:
                raise ValueError(f"节点 ID 重复或目录超过 {MAX_NODES} 个节点")
            seen_ids.add(ident)
            kind = raw.get("type")
            node = {"node_id": ident, "type": kind}
            if kind == "group":
                node["title"] = string(raw.get("title"), "分组标题")
                node["children"] = visit(raw.get("children"), place, depth + 1)
            elif kind == "page" and "children" not in raw:
                if candidate:
                    title = raw.get("title")
                    if not isinstance(title, str) or len(title) > 200:
                        raise ValueError("页标题最多 200 个字符")
                    ids = raw.get("cluster_ids")
                    if not isinstance(ids, list) or len(ids) > 2000:
                        raise ValueError("素材簇必须为列表")
                    node.update(title=title.strip(),
                                page_type=string(raw.get("page_type"), "页型"),
                                cluster_ids=list(dict.fromkeys(string(v, "素材簇 ID") for v in ids)))
                    if not assign_ids and raw.get("create_new") is True:
                        if raw.get("page_key") is not None:
                            raise ValueError("同一候选不能同时关联已有页和指定新建")
                        node["create_new"] = True
                key = raw.get("page_key")
                if not candidate or (key is not None and not assign_ids):
                    key = string(key, "页面键", 512)
                    if key in seen_keys:
                        raise ValueError(f"重复页面键 {key}")
                    seen_keys.add(key)
                    node["page_key"] = key
            else:
                raise ValueError(f"无效目录节点类型或页面含子节点 {place}")
            result.append(node)
        return result

    return tree(visit(value.get("nodes"), "model" if assign_ids else "root", 1))


def legacy_tree(sections: list[dict[str, Any]], *, candidate: bool = False) -> dict[str, Any]:
    nodes = []
    for si, section in enumerate(sections):
        group_id = node_id(f"legacy/{si}")
        children = []
        entries = section["page_hints" if candidate else "page_keys"]
        for pi, entry in enumerate(entries):
            suffix = pi if candidate else entry
            page = {"node_id": node_id(f"{group_id}/{suffix}"), "type": "page"}
            page.update(entry if candidate else {"page_key": entry})
            children.append(page)
        nodes.append({"node_id": group_id, "type": "group", "children": children,
                      "title": section["section_title"] or "未命名分组"})
    return tree(nodes)


def legacy_sections(nodes: list[dict[str, Any]], *, candidate: bool = False) -> list[dict[str, Any]]:
    """One-level projection for clients that predate tree support."""
    sections: list[dict[str, Any]] = []
    field = "page_hints" if candidate else "page_keys"
    for node in nodes:
        if node["type"] == "group":
            title = node["title"]
            pages = list(walk_pages(node["children"]))
        else:
            title, pages = "页面", [node]
        entries = ([{k: page[k] for k in ("title", "page_type", "cluster_ids")}
                    for page in pages] if candidate else [page["page_key"] for page in pages])
        sections.append({"section_title": title, field: entries})
    return sections
