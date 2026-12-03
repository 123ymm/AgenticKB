/**
 * 通用 markdown 渲染：marked 转 HTML → DOMPurify 消毒 → 返回 HTML 字符串。
 *
 * 与 help/renderMarkdown 的关系：抽自同一骨架，去掉帮助页特有的
 * 「第 NN 章」站内链接加工（那是帮助书侧处理，通用正文不需要）。
 * 消费方：WikiEditorPanel 预览、WikiReaderPanel 正文等制品渲染面。
 */
import { Marked, marked } from 'marked'
import type { Token, Tokens } from 'marked'
import DOMPurify from 'dompurify'
import { t } from '@/locales/t'

export function renderMarkdown(md: string): string {
  const raw = marked.parse(md, { async: false })
  return DOMPurify.sanitize(raw, { USE_PROFILES: { html: true } })
}

// ── Wiki 站内标记（63号批次2）──

const WIKI_REFERENCE_RE = /^\[\[([^\[\]\n]+)\]\]/

/** HTML 转义（属性值与内联文本共用——键/锚文本/unit_id 不可信，先转义再插值）。 */
function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

type SourceReference = Tokens.Generic & { target: string; standalone?: boolean }

function isSourceReference(token: Token): token is SourceReference {
  return token.type === 'wikiReference' && String(token.target).startsWith('src:')
}

const wikiMarkdown = new Marked()
wikiMarkdown.use({
  walkTokens(token) {
    if (token.type !== 'list_item' || token.task || token.tokens?.length !== 1) return
    const [content] = token.tokens
    if (content.type !== 'text' && content.type !== 'paragraph') return
    const inline: Token[] = content.tokens ?? []
    if (inline.every(part => isSourceReference(part) || (part.type === 'text' && !part.raw.trim()))) {
      for (const reference of inline.filter(isSourceReference)) reference.standalone = true
    }
  },
  extensions: [{
    name: 'wikiReference',
    level: 'inline',
    start(source) {
      const index = source.indexOf('[[')
      return index < 0 ? undefined : index
    },
    tokenizer(source) {
      const match = WIKI_REFERENCE_RE.exec(source)
      if (!match) return
      const separator = match[1].indexOf('|')
      const target = (separator < 0 ? match[1] : match[1].slice(0, separator)).trim()
      const label = separator < 0 ? '' : match[1].slice(separator + 1).trim()
      if (!target || (target.startsWith('src:') && (separator >= 0 || !target.slice(4).trim()))) return
      return { type: 'wikiReference', raw: match[0], target, label }
    },
    renderer(token) {
      const target = String(token.target)
      if (isSourceReference(token)) {
        const id = target.slice(4).trim()
        const unit = escapeHtml(id)
        if (token.standalone) {
          const label = escapeHtml(id.length > 16 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id)
          return `<button type="button" class="wiki-src wiki-src-entry" data-unit-id="${unit}" title="${unit}">${t('artifacts.utils.viewSourceSlice')} · ${label}</button>`
        }
        return '<sup class="wiki-src" data-unit-id="' + unit + '" title="' + unit + '">¶</sup>'
      }
      return '<a href="#" data-wiki-page="' + escapeHtml(target) + '">'
        + escapeHtml(String(token.label) || target) + '</a>'
    },
  }],
})

/** Parse references as inline tokens, so escaped syntax and code samples remain literal. */
export function renderWikiMarkdown(md: string): string {
  const html = wikiMarkdown.parse(md, { async: false })
  return DOMPurify.sanitize(html, { USE_PROFILES: { html: true } })
}

/** 点击委托：命中站内双链（a[data-wiki-page]，含内部节点冒泡）→ 目标页面键；否则 null。 */
export function extractWikiNavTarget(el: EventTarget | null): string | null {
  if (!(el instanceof Element)) return null
  return el.closest('a[data-wiki-page]')?.getAttribute('data-wiki-page') ?? null
}

/** 点击委托：命中正文引用或独立来源条目 → 切片 unit_id；否则 null。 */
export function extractWikiSrcUnit(el: EventTarget | null): string | null {
  if (!(el instanceof Element)) return null
  return el.closest('.wiki-src[data-unit-id]')?.getAttribute('data-unit-id') ?? null
}
