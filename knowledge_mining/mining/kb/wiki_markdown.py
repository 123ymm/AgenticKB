"""Parse and edit the Wiki annotations carried by ordinary Markdown."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import re
from typing import Any

from markdown_it import MarkdownIt

_MARKER = re.compile(r" {0,3}<!--[ \t]*(/?)section:([a-z][a-z0-9_-]{0,63})[ \t]*-->[ \t]*$")
_REFERENCE = re.compile(r"\[\[([^\[\]\n]+)\]\]")
_LINES = re.compile(r"[^\r\n]*(?:\r\n|[\r\n]|$)")


def _wiki_reference(state: Any, silent: bool) -> bool:
    match = _REFERENCE.match(state.src, state.pos, state.posMax)
    if match is None:
        return False
    target, _, label = match[1].partition("|")
    target = target.strip()
    if not target or (target.startswith("src:") and "|" in match[1]):
        return False
    if not silent:
        token = state.push("wiki_reference", "", 0)
        token.content = target
        token.meta = {"label": label.strip(), "line_offset": state.src.count("\n", 0, state.pos)}
    state.pos = match.end()
    return True


_MD = MarkdownIt("commonmark", {"html": True}).enable("table")
_MD.inline.ruler.before("link", "wiki_reference", _wiki_reference)


def wiki_references(body: str) -> list[tuple[str, str, int]]:
    """Links and source references in rendered Markdown, with 1-based lines."""
    return [
        (child.content, child.meta["label"], (token.map[0] if token.map else 0) + child.meta["line_offset"] + 1)
        for token in _MD.parse(body or "")
        for child in token.children or []
        if child.type == "wiki_reference"
    ]


def _lines(body: str) -> list[str]:
    return [line for line in _LINES.findall(body) if line]


def code_lines_and_source_lines(body: str) -> tuple[set[int], set[int]]:
    tokens = _MD.parse(body)
    codes = {line for token in tokens if token.type in {"fence", "code_block"} and token.map
             for line in range(*token.map)}
    return codes, _source_lines(tokens)


def _source_lines(tokens: list) -> set[int]:
    return {token.map[0] + child.meta["line_offset"]
            for token in tokens if token.map for child in token.children or []
            if child.type == "wiki_reference" and child.content.startswith("src:") and child.content[4:].strip()}


def wiki_issue(code: str, message: str, *, severity: str = "error", **location: Any) -> dict:
    return {"code": code, "severity": severity, "message": message, **location}


def block_definitions(definition: dict) -> dict[str, tuple[dict, tuple[str, ...], str]]:
    found: dict[str, tuple[dict, tuple[str, ...], str]] = {}

    def visit(blocks: list[dict], names: tuple[str, ...], parent: str) -> None:
        for block in blocks:
            path = (*names, block["name"])
            found[block["key"]] = (block, path, parent)
            visit(block.get("children", []), path, block["key"])

    visit(definition.get("blocks", []), (), "")
    return found


@dataclass
class _Block:
    key: str
    start: int
    end: int | None = None
    children: list[_Block] = field(default_factory=list)

    def ranges(self) -> list[tuple[int, int]]:
        assert self.end is not None
        cursor = self.start + 1
        ranges = []
        for child in self.children:
            if cursor < child.start:
                ranges.append((cursor, child.start))
            assert child.end is not None
            cursor = child.end + 1
        if cursor < self.end:
            ranges.append((cursor, self.end))
        return ranges or [(self.start + 1, self.start + 1)]


def _markers(lines: list[str], tokens: list) -> dict[int, tuple[bool, str]]:
    result = {}
    for token in tokens:
        if token.type != "html_block" or not token.map or token.map[1] != token.map[0] + 1:
            continue
        line = token.map[0]
        match = _MARKER.fullmatch(lines[line].rstrip("\r\n"))
        if match:
            result[line] = (bool(match[1]), match[2])
    return result


def export_wiki_markdown(body: str) -> str:
    lines = _lines(body)
    markers = _markers(lines, _MD.parse(body))
    exported = "".join(line for i, line in enumerate(lines) if i not in markers)
    # An EOF closing marker without its own line ending preserves the source's
    # original lack of a terminal newline.
    if markers.get(len(lines) - 1, (False, ""))[0] and not body.endswith(("\r", "\n")):
        return re.sub(r"(?:\r\n|[\r\n])$", "", exported)
    return exported


def _parse_blocks(
    markers: dict[int, tuple[bool, str]], fields: dict,
) -> tuple[dict[str, _Block], dict[str, list[str]], list[dict]]:
    stack: list[_Block] = []
    found: dict[str, _Block] = {}
    siblings: dict[str, list[str]] = defaultdict(list)
    issues = []
    for line, (closing, key) in markers.items():
        location = {"line": line + 1, "block_key": key}
        if closing:
            if not stack or stack[-1].key != key:
                issues.append(wiki_issue("block_unexpected_close", "正文块结束标记缺少对应起始标记，或发生交叉闭合。", **location))
            else:
                stack.pop().end = line
            continue
        parent = stack[-1].key if stack else ""
        if key not in fields:
            issues.append(wiki_issue("block_unknown", "此标记的正文块不在当前页型中。", **location))
        elif parent != fields[key][2]:
            issues.append(wiki_issue("block_wrong_parent", "正文块归属的上级与页型定义不一致。", **location))
        node = _Block(key, line)
        if key in found:
            issues.append(wiki_issue("block_duplicate", "同一正文块只能标记一次。", **location))
        else:
            found[key] = node
        if stack:
            stack[-1].children.append(node)
        siblings[parent].append(key)
        stack.append(node)
    issues.extend(
        wiki_issue("block_unclosed", "正文块缺少结束标记。", line=node.start + 1, block_key=node.key)
        for node in stack
    )
    return found, siblings, issues


def _has_content(tokens: list) -> bool:
    for i, token in enumerate(tokens):
        if token.type in {"code_block", "fence"} and token.content.strip():
            return True
        if token.type == "inline" and tokens[i - 1].type != "heading_open":
            for child in token.children or []:
                if child.type in {"image", "wiki_reference", "code_inline"} or (
                    child.type == "text" and child.content.strip()
                ):
                    return True
    return False


def _content_diagnostics(lines: list[str], fields: dict, found: dict, siblings: dict) -> list[dict]:
    issues = []
    effective: dict[str, bool] = {}
    for key, (definition, path, parent) in reversed(list(fields.items())):
        node = found.get(key)
        if node is None:
            if definition.get("required") and (not parent or parent in found):
                issues.append(wiki_issue("block_required", f"缺少必填正文块「{' / '.join(path)}」。", block_key=key))
            continue
        body_tokens = _MD.parse("\n".join("".join(lines[a:b]) for a, b in node.ranges()))
        own = _has_content(body_tokens)
        effective[key] = own or any(effective[child.key] for child in node.children)
        location = {"block_key": key, "line": node.start + 1}
        if definition.get("required") and not effective[key]:
            issues.append(wiki_issue("block_empty", f"必填正文块「{' / '.join(path)}」缺少有效内容。", **location))
        if definition.get("kind") == "blockquote" and own:
            if any(token.level == 0 and token.type not in {"blockquote_open", "blockquote_close",
                                                          "heading_open", "heading_close", "html_block"}
                   for token in body_tokens):
                issues.append(wiki_issue("block_expected_quote", "此块的正文请使用 Markdown 引用格式（>）。", **location))
        expected_order = [child["key"] for child in definition.get("children", []) if child["key"] in found]
        if siblings.get(key, []) != expected_order:
            issues.append(wiki_issue("block_order", "下级正文块的顺序与页型定义不同。", severity="warning", **location))
        if (definition.get("rules") or {}).get("citation_policy") == "per_item":
            source_lines = _source_lines(body_tokens)
            missing = any(
                item.type == "list_item_open" and item.map
                and source_lines.isdisjoint(range(*item.map))
                for item in body_tokens
            )
            if missing:
                issues.append(wiki_issue("block_item_citation", "此块有列表项缺少来源引用。", severity="warning", **location))
    expected_root = [key for key, (_, _, parent) in fields.items() if not parent and key in found]
    if siblings.get("", []) != expected_root:
        issues.append(wiki_issue("block_order", "顶层正文块的顺序与页型定义不同。", severity="warning"))
    return issues


def _segments(lines: list[str], tokens: list, fields: dict, found: dict) -> list[dict]:
    headings: list[dict] = []
    active: list[dict] = []
    for i, token in enumerate(tokens):
        if token.type != "heading_open" or token.level != 0 or not token.map:
            continue
        level = int(token.tag[1:])
        label = tokens[i + 1].content.strip()
        start = token.map[0]
        while active and active[-1]["level"] >= level:
            ancestor = active.pop()
            ancestor["end_line"] = min(ancestor["end_line"], start)
        if level == 1:
            continue
        segment = {"label": label, "start_line": start, "end_line": len(lines),
                   "level": level, "path": [s["label"] for s in active] + [label], "kind": "section"}
        enclosing = [node for node in found.values() if node.end is not None and node.start < start < node.end]
        if enclosing:
            segment["end_line"] = max(enclosing, key=lambda node: node.start).end
        active.append(segment)
        headings.append(segment)
    # A standalone leading quote can match a uniquely defined quote block.
    pieces = list(headings)
    for token in tokens:
        if token.level != 0 or token.type not in {"blockquote_open", "paragraph_open"} or not token.map:
            continue
        start, end = token.map
        parent = max((s for s in headings if s["start_line"] < start < s["end_line"]),
                     key=lambda s: s["start_line"], default=None)
        if token.type == "paragraph_open" and parent is not None:
            continue
        quoted = token.type == "blockquote_open"
        pieces.append({"label": "引用块" if quoted else "无标题段落", "kind": "blockquote" if quoted else "paragraph",
                       "start_line": start, "end_line": end, "path": parent["path"] if parent else []})
    for segment in pieces:
        start = segment["start_line"]
        encloses = [node for node in found.values() if node.end is not None and node.start < start < node.end]
        innermost = max(encloses, key=lambda node: node.start, default=None)
        if innermost is not None:
            segment["end_line"] = min(segment["end_line"], innermost.end)
        candidates = []
        for key, (definition, path, parent) in fields.items():
            if key in found or definition.get("kind", "section") != segment["kind"]:
                continue
            # Once inside an explicitly tagged block, its stable key identifies the parent.
            names = (path[-1],) if innermost is not None else path
            compared = segment["path"][-1:] if innermost is not None else segment["path"]
            matches = (list(names) == compared if segment["kind"] == "section"
                       else (parent == innermost.key if innermost else list(path[:-1]) == compared))
            if matches and (innermost is None or innermost.key == parent):
                candidates.append(key)
        segment["suggested_key"] = candidates[0] if len(candidates) == 1 else None
    counts = Counter(item["suggested_key"] for item in pieces)
    unique = {item["suggested_key"]: item for item in pieces
              if item["suggested_key"] and counts[item["suggested_key"]] == 1}
    for segment in pieces:
        key = segment["suggested_key"]
        parent = fields[key][2] if key else ""
        while parent and parent not in found and parent in unique:
            parent = fields[parent][2]
        if key not in unique or (parent and parent not in found):
            segment["suggested_key"] = None
    # Tagged text already belongs to a block; omit segments for its own heading/content.
    return sorted(
        (item for item in pieces
         if item["suggested_key"] or not any(
             node.end is not None and node.start < item["start_line"] < node.end
             for node in found.values())),
        key=lambda item: item["start_line"],
    )


def wiki_body_layout(body: str, definition: dict, *, include_layout: bool = True) -> dict:
    lines, tokens = _lines(body), _MD.parse(body)
    fields = block_definitions(definition)
    found, siblings, issues = _parse_blocks(_markers(lines, tokens), fields)
    valid_structure = not issues
    if valid_structure:
        issues = _content_diagnostics(lines, fields, found, siblings)
    result = {"issues": issues, "valid_structure": valid_structure}
    if include_layout:
        result["blocks"] = [
            {"key": key, "path": path, "parent": parent, "kind": block.get("kind", "section"),
             "required": bool(block.get("required")), "present": valid_structure and key in found,
             "ranges": found[key].ranges() if valid_structure and key in found else []}
            for key, (block, path, parent) in fields.items()
        ]
        result["segments"] = _segments(lines, tokens, fields, found) if valid_structure else []
    return result


def apply_wiki_block_assignments(body: str, definition: dict, assignments: list[dict]) -> str:
    lines, tokens = _lines(body), _MD.parse(body)
    fields = block_definitions(definition)
    markers = _markers(lines, tokens)
    found, _, issues = _parse_blocks(markers, fields)
    if issues:
        raise ValueError("请先在 Markdown 源码中修复已有正文块标记。")
    newline = "\r\n" if "\r\n" in body else "\n"
    opening, closing = defaultdict(list), defaultdict(list)
    protected = [token.map for token in tokens if token.map and token.type in
                 {"fence", "code_block", "html_block", "paragraph_open", "heading_open", "blockquote_open",
                  "bullet_list_open", "ordered_list_open", "table_open"}]
    for assignment in assignments:
        start, end, key = (assignment[field] for field in ("start_line", "end_line", "block_key"))
        if key not in fields or key in found:
            raise ValueError("目标块已存在或不在当前页型中。")
        if not 0 <= start < end <= len(lines) or any(a < start < b or a < end < b for a, b in protected):
            raise ValueError("请选择完整的 Markdown 段落，避免截断标题、列表或代码块。")
        opening[start].append((end, key))
        closing[end].append((start, key))
    result: list[str] = []
    for line_no in range(len(lines) + 1):
        if closing.get(line_no) and result and not result[-1].endswith(("\r", "\n")):
            result.append(newline)
        result.extend(f"<!-- /section:{key} -->{newline}" for _, key in sorted(closing[line_no], reverse=True))
        result.extend(f"<!-- section:{key} -->{newline}" for _, key in sorted(opening[line_no], reverse=True))
        if line_no < len(lines):
            result.append(lines[line_no])
    updated = "".join(result)
    if lines and not body.endswith(("\r", "\n")) and closing[len(lines)]:
        updated = updated.removesuffix(newline)
    updated_markers = _markers(_lines(updated), _MD.parse(updated))
    matched, _, issues = _parse_blocks(updated_markers, fields)
    if issues or any(assignment["block_key"] not in matched for assignment in assignments):
        raise ValueError("归属不能重复、交叉或放在错误的父块下。")
    return updated


def append_wiki_block(body: str, definition: dict, key: str) -> str:
    if key not in (fields := block_definitions(definition)):
        raise ValueError("目标块不在当前页型中。")
    lines = _lines(body)
    found, _, issues = _parse_blocks(_markers(lines, _MD.parse(body)), fields)
    if issues:
        raise ValueError("请先在 Markdown 源码中修复已有正文块标记。")
    if key in found:
        return body
    chain = []
    parent = key
    while parent and parent not in found:
        chain.append(parent)
        parent = fields[parent][2]
    insertion = found[parent].end if parent else len(lines)
    newline = "\r\n" if "\r\n" in body else "\n"
    preceding = "".join(lines[:insertion])
    if preceding and not preceding.endswith(("\r", "\n")):
        preceding += newline
    chunks = [newline] if preceding else []
    for block_key in reversed(chain):
        block_definition, path, _ = fields[block_key]
        chunks.append(f"<!-- section:{block_key} -->{newline}")
        if block_definition.get("kind") == "blockquote":
            chunks.append(f"> {newline}")
        else:
            heading = " ".join(block_definition["name"].splitlines())
            chunks.append(f"{'#' * min(6, len(path) + 1)} {heading}{newline}{newline}")
    chunks.extend(f"<!-- /section:{block_key} -->{newline}" for block_key in chain)
    updated = preceding + "".join(chunks) + "".join(lines[insertion:])
    layout = wiki_body_layout(updated, definition)
    if not layout["valid_structure"] or not any(block["key"] == key and block["present"] for block in layout["blocks"]):
        raise ValueError("无法插入正文块，请先检查未闭合的代码围栏或正文标记。")
    return updated


def annotate_legacy_wiki_body(body: str, definition: dict) -> str:
    if not definition.get("blocks") or _markers(_lines(body), _MD.parse(body)):
        return body
    layout = wiki_body_layout(body, definition)
    suggested = [
        {**segment, "block_key": segment["suggested_key"]}
        for segment in layout["segments"] if segment["suggested_key"]
    ]
    try:
        return apply_wiki_block_assignments(body, definition, suggested) if suggested else body
    except ValueError:
        return body
