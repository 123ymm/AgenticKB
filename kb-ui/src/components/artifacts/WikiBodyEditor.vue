<template>
  <div ref="editorRoot" class="wiki-body-editor">
    <div class="wiki-body-editor__bar">
      <el-button size="small" :type="mode === 'source' ? 'primary' : 'default'" @click="mode = 'source'">Markdown 源码</el-button>
      <el-button size="small" :type="mode === 'blocks' ? 'primary' : 'default'" :disabled="!defined || loading"
        data-test="wiki-body-block-mode" @click="open('blocks')">按块填写</el-button>
      <el-button size="small" :type="mode === 'match' ? 'primary' : 'default'" :disabled="!defined || loading"
        data-test="wiki-body-match" @click="open('match')">匹配正文块</el-button>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <template v-if="mode === 'source' || mode === 'match'">
      <div class="wiki-body-editor__bar">
        <el-button size="small" @click="showLink('source')">链接到 Wiki 页面</el-button>
        <span v-if="mode === 'match'" class="wiki-body-editor__note">选中一段完整的 Markdown，也可以手动指定归属。</span>
      </div>
      <textarea ref="sourceInput" class="wiki-body-editor__text" :rows="rows" :value="modelValue"
        aria-label="Markdown 正文" data-test="wiki-body-editor"
        @input="inputSource" @select="remember($event, 'source')" />
    </template>

    <template v-if="mode === 'blocks' && layout">
      <p v-if="!layout.valid_structure" class="wiki-body-editor__note">请先在源码中修复已有标记，再按块填写。</p>
      <p v-else-if="!layout.blocks.length" class="wiki-body-editor__note">当前页型可以直接使用 Markdown 正文。</p>
      <section v-for="block in layout.valid_structure ? layout.blocks : []" :key="block.key"
        class="wiki-body-editor__block" :data-wiki-block="block.key">
        <div class="wiki-body-editor__bar">
          <strong>{{ block.path.join(' / ') }}</strong>
          <el-tag size="small" effect="plain">{{ block.required ? '必填' : '可选' }}</el-tag>
          <el-button v-if="!block.present" size="small" :disabled="loading" @click="readLayout({ append_block: block.key })">添加正文块</el-button>
        </div>
        <template v-for="(range, index) in block.ranges" :key="range[0] + ':' + range[1]">
          <textarea class="wiki-body-editor__text" rows="4" :value="rangeText(block, index)"
            :aria-label="block.path.join(' / ') + ' Markdown'"
            @input="inputRange(block, index, $event)"
            @select="remember($event, rangeKey(block, index))" />
          <el-button size="small" @click="showLink(rangeKey(block, index))">链接到 Wiki 页面</el-button>
        </template>
      </section>
    </template>

    <section v-if="mode === 'match' && layout" class="wiki-body-editor__matches">
      <template v-if="layout.valid_structure">
        <div v-for="(segment, index) in layout.segments" :key="index" class="wiki-body-editor__match">
          <div>
            <strong>{{ segment.label }}</strong>
            <span class="wiki-body-editor__note">第 {{ segment.start_line + 1 }}–{{ segment.end_line }} 行</span>
            <pre>{{ lines(layout.body_md).slice(segment.start_line, segment.end_line).join('').slice(0, 240).trim() }}</pre>
          </div>
          <div>
            <el-select v-model="choices[index]" clearable placeholder="暂未归属" :aria-label="'归属 ' + segment.label">
              <el-option v-for="block in missingBlocks" :key="block.key" :label="block.path.join(' / ')" :value="block.key" />
            </el-select>
          </div>
        </div>
        <div class="wiki-body-editor__bar">
          <el-select v-model="manualKey" clearable placeholder="选区归属" aria-label="选区归属">
            <el-option v-for="block in missingBlocks" :key="block.key" :label="block.path.join(' / ')" :value="block.key" />
          </el-select>
          <el-button size="small" :disabled="!manualKey || !ranges.source || loading || !matchingSource"
            @click="assignSelection">为选区指定块</el-button>
          <el-button type="primary" size="small" :disabled="!choices.some(Boolean) || loading || !matchingSource"
            data-test="wiki-body-confirm-match" @click="confirmMatches">确认正文块归属</el-button>
        </div>
        <p v-if="!matchingSource" class="wiki-body-editor__note">正文已变更，请重新匹配后确认归属。</p>
        <el-button v-if="canProposeType && matchingSource && layout.segments.some(item => item.kind === 'section')"
          size="small" :disabled="loading" @click="proposeType">从 Markdown 标题新建页型</el-button>
      </template>
      <p v-else class="wiki-body-editor__note">请先修复已有正文块标记，再匹配。</p>
    </section>

    <ul v-if="mode !== 'source' && layout?.issues.length" class="wiki-body-editor__issues">
      <li v-for="(issue, index) in layout.issues" :key="index">
        {{ issue.severity === 'warning' ? '提示' : '待修复' }} · {{ issue.message }}
      </li>
    </ul>

    <el-dialog v-model="linkVisible" title="链接到 Wiki 页面" width="440px" append-to-body>
      <el-form label-position="top">
        <el-form-item label="目标页面">
          <el-select v-model="linkTarget" filterable :filter-method="(query: string) => linkQuery = query"
            placeholder="按标题或别名搜索">
            <el-option v-for="page in linkOptions" :key="page.page_key" :label="page.title" :value="page.page_key" />
          </el-select>
        </el-form-item>
        <el-form-item label="显示文字">
          <el-input v-model="linkLabel" placeholder="留空时使用目标页面标题" />
        </el-form-item>
        <el-alert v-if="linkError" :title="linkError" type="error" :closable="false" />
      </el-form>
      <template #footer>
        <el-button @click="linkVisible = false">取消</el-button>
        <el-button type="primary" :disabled="!linkTarget" @click="insertLink">插入链接</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import { useArtifactsApi } from '@/api/artifacts'
import { apiErrorDetail } from '@/api/proxyClient'
import type { WikiBlockAssignment, WikiBlockDefinition, WikiBodyLayout, WikiDiagnostic, WikiPageMeta } from '@/types/artifacts'

type Block = WikiBodyLayout['blocks'][number]
type EditorMode = 'source' | 'blocks' | 'match'
const props = withDefaults(defineProps<{
  modelValue: string
  artifactId: string
  pageType: string
  defined: boolean
  targets: WikiPageMeta[]
  rows?: number
  canProposeType?: boolean
}>(), { rows: 10, canProposeType: false })
const emit = defineEmits<{ 'update:modelValue': [body: string]; 'propose-type': [blocks: WikiBlockDefinition[]] }>()
const api = useArtifactsApi()
const mode = ref<EditorMode>('source')
const layout = shallowRef<WikiBodyLayout | null>(null)
const loading = ref(false)
const error = ref('')
const choices = ref<string[]>([])
const manualKey = ref('')
const sourceInput = ref<HTMLTextAreaElement | null>(null)
const editorRoot = ref<HTMLElement | null>(null)
const edits = new Map<string, string>()
const ranges = ref<Record<string, { start: number; end: number; original: string }>>({})
let requestId = 0
const matchingSource = computed(() => layout.value?.body_md === props.modelValue)
const missingBlocks = computed(() => layout.value?.blocks.filter(block => !block.present) ?? [])

const linkVisible = ref(false)
const linkQuery = ref('')
const linkTarget = ref('')
const linkLabel = ref('')
const linkError = ref('')
let linkToEdit = ''
let linkSelection: { start: number; end: number; original: string }
const linkOptions = computed(() => {
  const query = linkQuery.value.trim().toLocaleLowerCase()
  return props.targets.filter(page => [page.title, ...(page.aliases ?? [])]
    .some(value => value.toLocaleLowerCase().includes(query)))
})

const lines = (body: string) => body.match(/[^\r\n]*(?:\r\n|\r|\n|$)/g)?.filter(Boolean) ?? []
const rangeKey = (block: Block, index: number) => block.key + ':' + index

watch(() => props.pageType, () => {
  requestId += 1
  loading.value = false
  mode.value = 'source'
  layout.value = null
  edits.clear()
  ranges.value = {}
  error.value = ''
})

async function readLayout(options: { assignments?: WikiBlockAssignment[]; append_block?: string } = {}) {
  const id = ++requestId
  const body = props.modelValue
  const pageType = props.pageType
  loading.value = true
  error.value = ''
  try {
    const response = await api.getWikiBodyLayout(props.artifactId, { body_md: body, page_type: pageType, ...options })
    if (id !== requestId || body !== props.modelValue) return
    edits.clear()
    ranges.value = {}
    manualKey.value = ''
    layout.value = response
    choices.value = response.segments.map(segment => segment.suggested_key ?? '')
    if (response.body_md !== body) emit('update:modelValue', response.body_md)
  } catch (cause) {
    if (id === requestId) error.value = await apiErrorDetail(cause)
  } finally {
    if (id === requestId) loading.value = false
  }
}

async function open(next: EditorMode) {
  mode.value = next
  if (!layout.value || !matchingSource.value) await readLayout()
}

async function focusDiagnostic(issue: WikiDiagnostic): Promise<void> {
  if (!issue.line && issue.block_key && props.defined) {
    await open('blocks')
    await nextTick()
    const block = [...(editorRoot.value?.querySelectorAll<HTMLElement>('[data-wiki-block]') ?? [])]
      .find(item => item.dataset.wikiBlock === issue.block_key)
    if (block) {
      block.scrollIntoView?.({ block: 'center' })
      block.querySelector<HTMLElement>('textarea, button')?.focus({ preventScroll: true })
      return
    }
  }
  mode.value = 'source'
  await nextTick()
  const source = sourceInput.value
  if (!source) return
  source.scrollIntoView?.({ block: 'center' })
  source.focus({ preventScroll: true })
  if (issue.line) {
    const sourceLines = lines(source.value)
    const start = sourceLines.slice(0, issue.line - 1).join('').length
    const end = start + (sourceLines[issue.line - 1]?.replace(/[\r\n]+$/, '').length ?? 0)
    source.setSelectionRange(start, end)
    source.scrollTop = Math.max(0, (issue.line - Math.floor(props.rows / 2)) *
      (Number.parseFloat(getComputedStyle(source).lineHeight) || 20))
  }
}

defineExpose({ focusDiagnostic })

function rangeText(block: Block, index: number): string {
  const [start, end] = block.ranges[index]
  return edits.get(rangeKey(block, index)) ?? lines(layout.value?.body_md ?? '').slice(start, end).join('')
}

function updateRange(key: string, value: string) {
  if (!layout.value) return
  edits.set(key, value)
  const originalLines = lines(layout.value.body_md)
  const newline = layout.value.body_md.includes('\r\n') ? '\r\n' : '\n'
  const replacements = layout.value.blocks.flatMap(block => block.ranges.flatMap(([start, end], index) => {
    const edit = edits.get(rangeKey(block, index))
    return edit === undefined ? [] : [{ start, end, value: edit && !/[\r\n]$/.test(edit) ? edit + newline : edit }]
  }))
  for (const edit of replacements.sort((left, right) => right.start - left.start)) {
    originalLines.splice(edit.start, edit.end - edit.start, edit.value)
  }
  emit('update:modelValue', originalLines.join(''))
}

function inputRange(block: Block, index: number, event: Event) {
  const input = event.target as HTMLTextAreaElement
  const key = rangeKey(block, index)
  remember(event, key)
  updateRange(key, input.value)
}

function inputSource(event: Event) {
  remember(event, 'source')
  emit('update:modelValue', (event.target as HTMLTextAreaElement).value)
}

function remember(event: Event, key: string) {
  const input = event.target as HTMLTextAreaElement
  ranges.value[key] = { start: input.selectionStart, end: input.selectionEnd, original: input.value }
}

function confirmMatches() {
  if (!matchingSource.value || !layout.value) return
  const assignments = layout.value.segments.flatMap((segment, index) => choices.value[index]
    ? [{ start_line: segment.start_line, end_line: segment.end_line, block_key: choices.value[index] }]
    : [])
  if (assignments.length) void readLayout({ assignments })
}

function assignSelection() {
  const selected = ranges.value.source
  if (!matchingSource.value || !manualKey.value || !selected || selected.start >= selected.end) {
    error.value = '请先选中正文中的一个完整段落。'
    return
  }
  const preceding = selected.original.slice(0, selected.start)
  const through = selected.original.slice(0, selected.end)
  const start = preceding.split('\n').length - 1
  const end = through.split('\n').length - (through.endsWith('\n') ? 1 : 0)
  const originalLines = lines(selected.original)
  if (start >= end || originalLines.slice(0, start).join('').length !== selected.start
    || (through.length !== selected.original.length && !through.endsWith('\n') && selected.original[selected.end] !== '\n')) {
    error.value = '请按整行选择正文，选区须覆盖一个完整 Markdown 段落。'
    return
  }
  void readLayout({ assignments: [{ start_line: start, end_line: end, block_key: manualKey.value }] })
}

function proposeType() {
  if (!matchingSource.value || !layout.value) return
  const blocks: WikiBlockDefinition[] = []
  const path: { level: number; block: WikiBlockDefinition }[] = []
  for (const item of layout.value.segments) {
    if (item.kind !== 'section' || !item.level) continue
    while (path.length && path[path.length - 1].level >= item.level) path.pop()
    const block: WikiBlockDefinition = {
      key: 'section-' + (item.start_line + 1), name: item.label.slice(0, 120), kind: 'section', children: [],
    }
    const parent = path[path.length - 1]?.block
    ;(parent?.children ?? blocks).push(block)
    path.push({ level: item.level, block })
  }
  if (blocks.length) emit('propose-type', blocks)
}

function showLink(key: string) {
  linkToEdit = key
  if (key === 'source' && sourceInput.value) {
    const input = sourceInput.value
    ranges.value.source = { start: input.selectionStart, end: input.selectionEnd, original: input.value }
  }
  const block = layout.value?.blocks.find(item => item.key === key.split(':')[0])
  const original = key === 'source' ? props.modelValue : block ? rangeText(block, Number(key.split(':')[1])) : ''
  const stored = ranges.value[key]
  linkSelection = stored && stored.original.replace(/\r\n?/g, '\n') === original.replace(/\r\n?/g, '\n')
    ? stored : { start: original.length, end: original.length, original }
  linkQuery.value = ''
  linkTarget.value = ''
  linkLabel.value = linkSelection.original.slice(linkSelection.start, linkSelection.end)
  linkError.value = ''
  linkVisible.value = true
}

function insertLink() {
  const target = props.targets.find(page => page.page_key === linkTarget.value)
  if (!target) return
  const label = linkLabel.value.trim() || target.title
  if (/[\[\]|\r\n]/.test(target.page_key) || /[\[\]\r\n]/.test(label)) {
    linkError.value = '请选择可链接的页面，并填写不含方括号的单行显示文字。'
    return
  }
  const { original, start, end } = linkSelection
  const updated = original.slice(0, start) + '[[' + target.page_key + '|' + label + ']]' + original.slice(end)
  if (linkToEdit === 'source') emit('update:modelValue', updated)
  else updateRange(linkToEdit, updated)
  linkVisible.value = false
}
</script>

<style scoped>
.wiki-body-editor, .wiki-body-editor__block, .wiki-body-editor__matches { display: grid; gap: 8px; }
.wiki-body-editor__bar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.wiki-body-editor__bar :deep(.el-button + .el-button) { margin-left: 0; }
.wiki-body-editor__bar :deep(.el-select) { width: 180px; }
.wiki-body-editor__text {
  box-sizing: border-box; width: 100%; resize: vertical; padding: 8px 10px;
  border: 1px solid var(--el-border-color); background: var(--el-fill-color-blank);
  border-radius: 6px; color: var(--el-text-color-primary); font: 13px/1.6 Consolas, monospace;
}
.wiki-body-editor__block, .wiki-body-editor__match { padding: 8px; border: 1px solid var(--el-border-color-light); border-radius: 6px; }
.wiki-body-editor__match { display: grid; grid-template-columns: minmax(0, 1fr) minmax(130px, 28%); gap: 10px; }
.wiki-body-editor__match pre { white-space: pre-wrap; overflow-wrap: anywhere; margin: 4px 0 0; }
.wiki-body-editor__note, .wiki-body-editor__issues { color: var(--el-text-color-secondary); font-size: 12px; }
.wiki-body-editor__note { margin: 0 0 0 6px; }
</style>
