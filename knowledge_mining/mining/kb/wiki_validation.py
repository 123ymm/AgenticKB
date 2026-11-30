"""Deterministic validation shared by draft writes, review and publishing."""
from __future__ import annotations

import math
from typing import Any

from .wiki_markdown import code_lines_and_source_lines, wiki_body_layout, wiki_issue, wiki_references
from .wiki_schema import wiki_page_types

_SPECIAL_TYPES = {"contradiction", "open_question", "glossary"}
DENSITY_STREAK = 3

# The browser/MCP source reader and the publication check use the same
# historical snapshot membership predicate.
WIKI_SOURCE_OWNERSHIP = """
    EXISTS (
        SELECT 1 FROM asset_build_document_snapshots bs
        JOIN asset_builds b ON b.id = bs.build_id
        JOIN asset_documents d ON d.id = bs.document_id
         AND d.kb_id = b.kb_id AND d.deleted_at IS NULL
        WHERE bs.document_snapshot_id = u.snapshot_id
          AND b.kb_id = pv.kb_id
          AND b.status IN ('validated', 'published')
          AND bs.selection_status = 'active'
    )
"""


def provenance_ids(pages: list[dict]) -> set[str]:
    return {unit for page in pages for entry in page.get("provenance") or []
            if isinstance(entry, dict) and isinstance(entry.get("unit_ids"), list)
            for unit in entry["unit_ids"] if isinstance(unit, str)}


async def resolve_wiki_source_ids(conn: Any, artifact_id: str, unit_ids: set[str]) -> set[str]:
    if not unit_ids:
        return set()
    cur = await conn.execute(
        f"""WITH pv AS (
            SELECT DISTINCT e->>'kb_id' AS kb_id, e->>'snapshot_id' AS snapshot_id,
                            unit.id AS unit_id
            FROM kb_wiki_pages p
            CROSS JOIN LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(p.provenance) = 'array'
                     THEN p.provenance ELSE '[]'::jsonb END) AS e
            CROSS JOIN LATERAL jsonb_array_elements_text(
                CASE WHEN jsonb_typeof(e->'unit_ids') = 'array'
                     THEN e->'unit_ids' ELSE '[]'::jsonb END) AS unit(id)
            WHERE p.artifact_id = %s AND p.revision = 0 AND unit.id = ANY(%s)
        )
        SELECT DISTINCT u.representation_id FROM pv
        JOIN asset_retrieval_units_v2 u ON u.representation_id = pv.unit_id
         AND u.snapshot_id = pv.snapshot_id
        WHERE {WIKI_SOURCE_OWNERSHIP}""",
        (artifact_id, sorted(unit_ids)),
    )
    return {row["representation_id"] for row in await cur.fetchall()}


def wiki_page_targets(pages: list[dict]) -> dict[str, str]:
    targets = {page["page_key"]: page["page_key"] for page in pages if page.get("page_key")}
    for page in pages:
        fm = page.get("frontmatter") or {}
        aliases = fm.get("aliases") if isinstance(fm, dict) else None
        if not page.get("page_key") or not isinstance(aliases, list):
            continue
        for alias in aliases:
            if isinstance(alias, str) and alias.strip():
                targets.setdefault(alias.strip(), page["page_key"])
    return targets


def _field_matches(value: Any, field: dict) -> bool:
    kind = field.get("type")
    if kind == "text":
        return isinstance(value, str)
    if kind == "number":
        return type(value) is int or (type(value) is float and math.isfinite(value))
    if kind == "boolean":
        return isinstance(value, bool)
    return isinstance(value, str) and value in field.get("options", [])


def _frontmatter_issues(page_type: str, values: dict, definition: dict) -> list[dict]:
    issues = []
    for field in definition.get("metadata_fields", []):
        key = field["key"]
        value = values.get(key)
        if value is None or (field["type"] == "text" and isinstance(value, str) and not value.strip()):
            if field.get("required"):
                issues.append(wiki_issue("field_required", f"请填写「{field['name']}」。", field_key=key))
        elif not _field_matches(value, field):
            issues.append(wiki_issue("field_invalid", f"「{field['name']}」应符合定义的类型或枚举选项。", field_key=key))
        elif page_type == "open_question" and key == "question" and not value.rstrip().endswith(("?", "？")):
            issues.append(wiki_issue("field_invalid", "开放问题须以 ? 或 ？ 结尾。", field_key=key))
    for key in ("aliases", "tags"):
        value = values.get(key)
        if value is not None and (not isinstance(value, list) or not all(isinstance(item, str) for item in value)):
            issues.append(wiki_issue("field_invalid", f"{key} 应为字符串数组。", field_key=key))
    return issues


def density_streak(body: str) -> bool:
    streak = 0
    codes, sources = code_lines_and_source_lines(body)
    for number, line in enumerate(body.splitlines()):
        if number in codes:
            streak = 0
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            streak = 0 if number in sources else streak + 1
            if streak >= DENSITY_STREAK:
                return True
        elif stripped:
            streak = 0
    return False


def wiki_page_diagnostics(
    pages: list[dict], schema: dict | None, source_ids: set[str], *, only_page: str | None = None,
) -> list[dict]:
    """Return issues without mutating page content or derived link records."""
    definitions = wiki_page_types(schema) if schema is not None else {}
    targets = wiki_page_targets(pages)
    issues = []
    for page in pages:
        key = page["page_key"]
        if only_page is not None and key != only_page:
            continue
        kind = page["page_type"]
        body = page.get("body_md") or ""
        found = []
        if kind in definitions:
            found.extend(wiki_body_layout(body, definitions[kind], include_layout=False)["issues"])
            values = page.get("frontmatter")
            if values is not None and not isinstance(values, dict):
                found.append(wiki_issue("invalid_frontmatter", "页面属性须为 JSON 对象。"))
            else:
                found.extend(_frontmatter_issues(kind, values or {}, definitions[kind]))
        elif schema is not None:
            found.append(wiki_issue("invalid_page_type", f"页型「{kind}」未定义，请为页面重新选择页型。"))
        for target, _, line in dict.fromkeys(wiki_references(body)):
            if target.startswith("src:"):
                unit_id = target[4:].strip()
                if unit_id not in source_ids:
                    found.append(wiki_issue("source_not_found", f"悬空引用「{unit_id}」，来源切片无法解析。",
                                            line=line, target=unit_id))
            elif schema is not None and target not in targets:
                found.append(wiki_issue("wiki_link_not_found", f"站内链接目标「{target}」不存在。", line=line, target=target))
        if kind not in _SPECIAL_TYPES and not page.get("provenance"):
            if page.get("origin") == "machine":
                found.append(wiki_issue("provenance_required", "machine 页 provenance 缺失。"))
            elif page.get("origin") == "manual":
                found.append(wiki_issue("provenance_missing", "人工页未登记 provenance。", severity="warning"))
        if density_streak(body):
            found.append(wiki_issue("citation_density", "密度告警（连续≥3 事实句无引用）。", severity="warning"))
        issues.extend({**issue, "page_key": key} for issue in found)
    return issues


def wiki_diagnostic_messages(issues: list[dict], severity: str) -> list[str]:
    return [f"{issue['page_key']}: {issue['message']}" if issue.get("page_key") else issue["message"]
            for issue in issues if issue["severity"] == severity]
