from knowledge_mining.mining.kb.wiki_markdown import (
    annotate_legacy_wiki_body, append_wiki_block, export_wiki_markdown,
    wiki_body_layout, wiki_references,
)
from knowledge_mining.mining.kb.wiki_validation import wiki_page_diagnostics


DEFINITION = {
    "key": "faq",
    "blocks": [
        {"key": "answer", "name": "解答", "required": True, "children": [
            {"key": "details", "name": "详情", "required": True, "children": [
                {"key": "remarks", "name": "说明", "required": True, "kind": "blockquote"},
            ]},
        ]},
        {"key": "optional", "name": "可选", "children": [
            {"key": "child", "name": "补充", "required": True},
        ]},
    ],
    "metadata_fields": [
        {"key": "count", "name": "数量", "type": "number", "required": True},
        {"key": "enabled", "name": "启用", "type": "boolean", "required": True},
    ],
}


def test_three_levels_can_match_and_export_without_reformatting():
    raw = "# 示例\r\n\r\n## 解答\r\n\r\n### 详情\r\n\r\n> 有效正文。"
    tagged = annotate_legacy_wiki_body(raw, DEFINITION)
    assert tagged.count("<!-- section:") == 3
    assert export_wiki_markdown(tagged) == raw
    assert wiki_body_layout(tagged, DEFINITION)["issues"] == []
    without_content = append_wiki_block("", DEFINITION, "remarks")
    assert {issue["block_key"] for issue in wiki_body_layout(without_content, DEFINITION)["issues"]} == {
        "answer", "details", "remarks",
    }


def test_code_and_ambiguous_headings_are_left_alone():
    raw = (
        "~~~md\n<!-- section:answer -->\n## 解答\n[[ghost]]\n~~~\n\n"
        "    <!-- section:details -->\n    [[src:fake]]\n\n"
        "## 解答\n\n甲\n\n## 解答\n\n乙\n\n`[[例子]]` [[页面|文字]]"
    )
    assert export_wiki_markdown(raw) == raw
    assert all(segment["suggested_key"] is None for segment in wiki_body_layout(raw, DEFINITION)["segments"])
    assert [(target, text) for target, text, _ in wiki_references(raw)] == [("页面", "文字")]


def test_zero_and_false_values_coexist_with_resolvable_aliases():
    body = annotate_legacy_wiki_body("## 解答\n\n### 详情\n\n> [[别名|跳转]]\n", DEFINITION)
    page = {"page_key": "a", "page_type": "faq", "body_md": body, "origin": "manual",
            "frontmatter": {"count": 0, "enabled": False, "aliases": ["别名"]}}
    schema = {"page_types": [DEFINITION]}
    assert [issue["code"] for issue in wiki_page_diagnostics([page], schema, set())] == ["provenance_missing"]
    page["body_md"] = body.replace("[[别名|跳转]]", "[[不存在]] [[src:ghost]]")
    page["frontmatter"]["enabled"] = "false"
    assert {issue["code"] for issue in wiki_page_diagnostics([page], schema, set())
            if issue["severity"] == "error"} == {"field_invalid", "wiki_link_not_found", "source_not_found"}
