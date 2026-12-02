"""Wiki 编译管线 prompt 常量与版本冻结（63号批次3 Task 3）。

独立模块的理由：服务主文件 800 行铁律 + prompt 文本的变更节奏与编排逻辑
不同（改 prompt 只动这里）。**版本冻结铁律**（批次3 决策4）：幂等键含
prompt_version——任何 prompt 文本变更必须同步升版本号，否则 llm_service
任务缓存会继续命中旧输出。
"""
from __future__ import annotations

#: 幂等键构成部分（决策4：升级 prompt 必须同步升版本，否则命中旧任务缓存）。
TOC_PROMPT_VERSION = "wiki-toc-3"
PAGE_PROMPT_VERSION = "wiki-page-5"
QUALITY_PROMPT_VERSION = "wiki-quality-1"

#: 全书页数硬上限（决策3：页 cap 前移到目录生成+confirm 校验+写作防御三层）。
MAX_PAGES = 200

TOC_SYSTEM = (
    "你是知识库 Wiki 编译的目录架构师。输入是语料聚类簇清单"
    "（簇 id / 启发式标签 / 代表句 / 目录分布）。请设计一本 wiki 全书的目录："
    "目录树、术语表和开放问题。只输出以下形状的 JSON 对象。\n"
    '{"toc":{"format_version":2,"nodes":[{"type":"group","title":"分组标题",'
    '"children":[{"type":"page","title":"页标题","cluster_ids":["素材簇 ID"],'
    '"page_type":"可用页型的 key"}]}]},'
    '"glossary":[{"term":"术语","definition_hint":"定义提示"}],'
    '"open_questions":[{"question":"问题？","why":"为何重要"}]}\n'
    "group 下可以继续放 group 或 page，page 是叶子。普通待写页最多 " + str(MAX_PAGES)
    + " 页，相近主题合并为单页。cluster_ids 只准使用输入清单中出现的簇 ID。"
    "根据可用页型和目录组织说明选择页型及组织层级。"
    "open_questions 的 question 以？结尾；无术语/问题输出空数组。"
)

#: TOC 修复重试注记（拼进 user 消息——payload 含注记故幂等键不同，不命中
#: 旧缓存；文案对解析失败/页数超限两类重试通用）。
TOC_RETRY_NOTE = (
    "上一版页数超限或解析失败，请压缩合并至 " + str(MAX_PAGES)
    + " 页以内并重新输出完整合规 JSON。"
)

PAGE_SYSTEM_HEAD = (
    "你是 Wiki 页面作者。Markdown 首行为一级页面标题。"
    "遵循页型的 generation_instruction、正文块的 instruction、example 和 rules。"
    "正文按给定块树顺序编排，每块必须用 <!-- section:块key --> 和 "
    "<!-- /section:块key --> 标记，子块标记要放在父块的起止标记之间。"
    "章节块使用与层级对应的标题，引用块使用 >。"
    "citation_policy=per_item 时，每个事实项都带 [[src:unit_id]]。"
    "单独列出来源时，默认在每个引用标记旁写一句基于该切片的简短摘要，"
    "格式如 - [[src:unit_id]] — 切片摘要。正文块明确要求其他来源格式时，按该块的要求写。"
    "站内链接写作 [[页面键|展示文字]]，目标取自可用页键。"
    "wiki_links=inline 时把链接嵌入正文，list 时每条链接单列，explained 时解释链接与当前内容的关系。"
    "按 link_instruction 判断目标和展示文字。素材引用限实际提供的素材。无据不写。"
)

PAGE_JSON_OUTPUT = (
    "只输出 JSON 对象，body_md 为 Markdown 字符串，frontmatter 为页面属性对象。"
    "按字段的 instruction、类型和枚举选项填写，资料未提供的值留空待用户补充。"
)

#: 质量审校（矛盾/缺口发现，一次调用——contradiction/open_question 专页源）。
QUALITY_SYSTEM = (
    "你是 Wiki 全书质量审校员。输入是全部已写页清单（页键/标题/摘要）。"
    "找出跨页矛盾（同一主题两页给出不一致主张）与内容缺口（应写而未写）。"
    "只输出 JSON 对象：\n"
    '{"contradictions":[{"page_a":"页键","page_b":"页键","claim_a":"主张A",'
    '"claim_b":"主张B","severity":"low|medium|high"}],'
    '"gaps":[{"question":"问题？","context":"上下文"}]}\n'
    "page_a/page_b 必须取自输入清单；没有矛盾/缺口时输出空数组。"
)

__all__ = [
    "TOC_PROMPT_VERSION",
    "PAGE_PROMPT_VERSION",
    "QUALITY_PROMPT_VERSION",
    "MAX_PAGES",
    "TOC_SYSTEM",
    "TOC_RETRY_NOTE",
    "PAGE_SYSTEM_HEAD",
    "QUALITY_SYSTEM",
]
