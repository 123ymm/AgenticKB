"""Versioned Wiki page-type definitions and their storage contract."""
from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


WikiKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Instruction = Annotated[str, StringConstraints(max_length=4000)]
PositiveCount = Annotated[int, Field(gt=0, strict=True)]
SYSTEM_METADATA = {"aliases", "tags", "type", "suggested_sources", "related_pages",
                   "source_a", "source_b", "definition_source"}


class _SchemaModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WikiBlockRules(_SchemaModel):
    citation_policy: Literal["per_item"] | None = None
    wiki_links: Literal["inline", "list", "explained"] | None = None
    link_instruction: Instruction = ""


class WikiBlock(_SchemaModel):
    key: WikiKey
    name: Name
    kind: Literal["section", "blockquote"] = "section"
    required: bool = False
    instruction: Instruction = ""
    example: Instruction = ""
    rules: WikiBlockRules = Field(default_factory=WikiBlockRules)
    children: list[WikiBlock] = Field(default_factory=list, max_length=256)


class WikiField(_SchemaModel):
    key: WikiKey
    name: Name
    type: Literal["text", "number", "boolean", "enum"]
    required: bool = False
    description: Instruction = ""
    instruction: Instruction = ""
    options: list[Name] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_options(self) -> WikiField:
        if self.key in SYSTEM_METADATA:
            raise ValueError(f"系统页面属性不可重定义：{self.key}")
        if self.type == "enum":
            if not self.options or len(self.options) != len(set(self.options)):
                raise ValueError(f"枚举选项不能为空或重复：{self.key}")
        elif self.options:
            raise ValueError(f"仅枚举属性支持 options：{self.key}")
        return self


class WikiPageType(_SchemaModel):
    key: WikiKey
    name: Name
    description: Instruction = ""
    generation_instruction: Instruction = ""
    blocks: list[WikiBlock] = Field(default_factory=list, max_length=256)
    metadata_fields: list[WikiField] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_structure(self) -> WikiPageType:
        keys: set[str] = set()
        pending = [(block, 1) for block in self.blocks]
        while pending:
            block, depth = pending.pop()
            if block.key in keys:
                raise ValueError(f"正文块标识重复：{block.key}")
            if depth > 32 or len(keys) >= 256:
                raise ValueError("正文块层级或数量超限")
            if block.kind == "blockquote" and block.children:
                raise ValueError(f"引用块必须为叶子：{block.key}")
            keys.add(block.key)
            pending.extend((child, depth + 1) for child in block.children)
        if len(self.metadata_fields) != len({field.key for field in self.metadata_fields}):
            raise ValueError(f"页面属性标识重复：{self.key}")
        return self


class WikiDirectory(_SchemaModel):
    generation_instruction: Instruction = ""


class WikiClusterConfig(_SchemaModel):
    assignment_threshold: float = Field(default=0.62, ge=-1, le=1, strict=True)
    merge_threshold: float = Field(default=0.85, ge=-1, le=1, strict=True)
    max_cluster_size: PositiveCount = 100


class WikiSpecialPageLimits(_SchemaModel):
    glossary: PositiveCount = 30
    open_question: PositiveCount = 20


class WikiCompileConfig(_SchemaModel):
    cluster: WikiClusterConfig = Field(default_factory=WikiClusterConfig)
    toc_top_clusters: PositiveCount = 150
    toc_target_pages: Annotated[int, Field(ge=1, le=200, strict=True)] | None = None
    writing_units_per_cluster: PositiveCount = 12
    pages_per_batch: PositiveCount = 25
    special_page_limits: WikiSpecialPageLimits = Field(default_factory=WikiSpecialPageLimits)


class WikiSchema(_SchemaModel):
    schema_format_version: Literal[1] = 1
    page_types: list[WikiPageType] = Field(min_length=1, max_length=100)
    directory: WikiDirectory = Field(default_factory=WikiDirectory)
    compile_config: WikiCompileConfig = Field(default_factory=WikiCompileConfig)

    @model_validator(mode="after")
    def validate_page_types(self) -> WikiSchema:
        if len({definition.key for definition in self.page_types}) != len(self.page_types):
            raise ValueError("页型标识重复")
        return self


def legacy_wiki_schema() -> dict:
    """Pinned schema for pre-customization versions and newly initialized drafts."""
    page_types = [
        WikiPageType(key="topic", name="主题页", blocks=[
            WikiBlock(key="summary", name="摘要", kind="blockquote", required=True),
            WikiBlock(key="facts", name="核心事实", required=True,
                      rules=WikiBlockRules(citation_policy="per_item")),
            WikiBlock(key="related", name="相关页面"),
            WikiBlock(key="sources", name="来源"),
        ]),
        WikiPageType(key="contradiction", name="矛盾页", blocks=[
            WikiBlock(key="claims", name="双方主张", required=True),
            WikiBlock(key="analysis", name="分析", required=True),
            WikiBlock(key="resolution", name="裁决", required=True),
        ], metadata_fields=[
            WikiField(key="claim_a", name="主张 A", type="text", required=True),
            WikiField(key="claim_b", name="主张 B", type="text", required=True),
            WikiField(key="severity", name="严重程度", type="enum", required=True,
                      options=["low", "medium", "high"]),
        ]),
        WikiPageType(key="open_question", name="开放问题页", blocks=[
            WikiBlock(key="question", name="问题", required=True),
            WikiBlock(key="sources", name="建议补材", required=True),
        ], metadata_fields=[
            WikiField(key="question", name="问题", type="text", required=True),
            WikiField(key="priority", name="优先级", type="text", required=True),
        ]),
        WikiPageType(key="glossary", name="术语页", blocks=[
            WikiBlock(key="definition", name="定义", required=True),
        ], metadata_fields=[
            WikiField(key="term", name="术语", type="text", required=True),
        ]),
    ]
    return WikiSchema(page_types=page_types).model_dump(mode="json")


def wiki_page_types(schema: dict) -> dict[str, dict]:
    return {definition["key"]: definition for definition in schema["page_types"]}


def wiki_system_locks() -> dict:
    return {
        definition["key"]: {
            "block_keys": [block["key"] for block in definition["blocks"]],
            "field_keys": [item["key"] for item in definition["metadata_fields"]],
        }
        for definition in legacy_wiki_schema()["page_types"] if definition["key"] != "topic"
    }


def validate_wiki_schema(value: WikiSchema) -> dict:
    result = value.model_dump(mode="json")
    if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > 256_000:
        raise ValueError("Wiki 定义超过 256 KB")
    supplied = wiki_page_types(result)
    for key, builtin in wiki_page_types(legacy_wiki_schema()).items():
        definition = supplied.get(key)
        if definition is None:
            raise ValueError(f"内置页型不可删除：{key}")
        if key == "topic":
            continue
        blocks = {block["key"]: block for block in definition["blocks"]}
        system_blocks = {block["key"] for block in builtin["blocks"]}
        pending = list(definition["blocks"])
        while pending:
            block = pending.pop()
            if block["key"] not in system_blocks and block["required"]:
                raise ValueError(f"内置专页新增的正文块须为可选：{key}/{block['key']}")
            pending.extend(block["children"])
        for block in builtin["blocks"]:
            current = blocks.get(block["key"])
            if current is None or (current["kind"], current["required"]) != (block["kind"], True):
                raise ValueError(f"内置正文块须保留：{key}/{block['key']}")
        fields = {field["key"]: field for field in definition["metadata_fields"]}
        for field in builtin["metadata_fields"]:
            current = fields.get(field["key"])
            if current is None or any(current[k] != field[k] for k in ("type", "required", "options")):
                raise ValueError(f"内置属性须保留：{key}/{field['key']}")
    return result
