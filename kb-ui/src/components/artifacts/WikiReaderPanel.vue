<template>
  <div class="wiki-reader" data-test="wiki-reader">
    <!-- 加载中/清单失败/未发布（current_revision=0 → 清单为空即判）——单 EmptyState，不白屏 -->
    <EmptyState
      v-if="loading || !!loadFailedText || (!canWrite && pages.length === 0)"
      :text="emptyText"
      data-test="wiki-reader-empty"
    />

    <!-- 统一三栏（2026-11-13 拍板，高保真 ar-wiki 语言）：一张壳卡发丝线分栏——
         左=软底目录轨（检索/分节/拖拽）｜中=阅读面（正文即排版，无内框）｜
         右=近邻力导向图+溯源。设计态=canWrite 开写入口，运行态=同款只读。 -->
    <template v-else>
      <!-- 未选页时收成两轨（右栏 v-if 不渲染——固定三轨会留 282px 空白洞） -->
      <div class="wiki-reader__shell" :class="{ 'is-two-col': !page }">
      <aside ref="directoryRail" class="wiki-reader__toc">
        <div class="wiki-reader__rail-head">
          <span class="wiki-reader__rail-label">{{ t('artifacts.reader.pageToc') }}</span>
          <span class="wiki-reader__rail-count">{{ t('artifacts.reader.pageCount', { n: sortedPages.length }) }}</span>
        </div>

        <!-- 检索区（批次4）：回车/图标触发，结果渲染在侧栏 -->
        <div v-if="revision === undefined" class="wiki-reader__search">
          <el-input
            v-model="searchQuery"
            size="small"
            clearable
            :placeholder="t('artifacts.reader.searchPlaceholder')"
            data-test="wiki-reader-search-input"
            @keyup.enter="runSearch"
          >
            <template #suffix>
              <button
                type="button"
                class="wiki-reader__search-go"
                data-test="wiki-reader-search-btn"
                :aria-label="t('artifacts.reader.search')"
                :disabled="searchLoading"
                @click="runSearch"
              >
                <el-icon v-if="searchLoading" class="is-loading"><Loading /></el-icon>
                <el-icon v-else><Search /></el-icon>
              </button>
            </template>
          </el-input>
          <div
            v-if="searchResults.length"
            class="wiki-reader__search-list"
            data-test="wiki-reader-search-list"
          >
            <button
              v-for="(hit, index) in searchResults"
              :key="`${hit.unit_key}-${index}`"
              type="button"
              class="wiki-reader__search-hit"
              data-test="wiki-reader-search-hit"
              @click="goToKey(hit.page_key)"
            >
              <span class="wiki-reader__search-hit-title">{{ hit.title || hit.page_key }}</span>
              <span class="wiki-reader__search-hit-snippet">{{ hit.snippet }}</span>
            </button>
          </div>
          <p
            v-else-if="searchDone"
            class="wiki-reader__search-none"
            data-test="wiki-reader-search-none"
          >{{ t('artifacts.reader.noResults') }}</p>
        </div>

        <div class="wiki-reader__toc-body">
          <div v-if="editable && missingTocNodes.length" class="wiki-reader__toc-issues">
            <button v-for="leaf in missingTocNodes" :key="leaf.node_id" type="button"
              :data-missing-node="leaf.node_id" :disabled="tocSaving" @click="removeMissingNode(leaf.node_id)">
              {{ t('artifacts.reader.removeMissing', { key: leaf.page_key }) }}
            </button>
          </div>
          <!-- @vue-generic {WikiTocLeaf} -->
          <WikiDirectoryTree :nodes="tocNodes" :editable="editable && !tocSaving" hide-node-actions
            @change="markTocDirty">
            <template #page="{ page: leaf }">
              <button v-if="pageByKey.get(leaf.page_key)" type="button" class="wiki-reader__toc-item"
                :class="{ 'is-active': leaf.page_key === selectedKey }" data-test="wiki-reader-toc-item"
                @click="selectPage(leaf.page_key)">
                <span class="wiki-reader__toc-title">{{ pageByKey.get(leaf.page_key)?.title }}</span>
                <span class="wiki-reader__toc-sub">
                  {{ pageTypeMeta(pageByKey.get(leaf.page_key)!.page_type)?.label ?? pageByKey.get(leaf.page_key)!.page_type }}
                  {{ pageByKey.get(leaf.page_key)?.origin === 'manual' ? t('artifacts.reader.manualBadge') : '' }}
                </span>
              </button>
              <span v-else class="wiki-reader__toc-sub">{{ t('artifacts.reader.missingPage', { key: leaf.page_key }) }}</span>
            </template>
          </WikiDirectoryTree>

          <button
            v-if="editable"
            type="button"
            class="wiki-reader__toc-add-section"
            data-test="wiki-toc-add-section"
            @click="addDirectoryGroup"
          >{{ t('artifacts.reader.addGroup') }}</button>
        </div>

        <div v-if="canWrite" class="wiki-reader__rail-foot">
          <button
            type="button"
            class="wiki-reader__rail-new"
            data-test="wiki-new-page"
            @click="startNewPage"
          >{{ t('artifacts.reader.newPage') }}</button>
          <button
            v-if="tocDirty"
            type="button"
            class="wiki-reader__rail-save"
            data-test="wiki-toc-save"
            :disabled="tocSaving"
            @click="saveToc"
          >{{ t('artifacts.reader.saveToc') }}</button>
        </div>
      </aside>

      <section v-loading="pageLoading" class="wiki-reader__main">
        <template v-if="page">
          <!-- 页头只保留一枚来源章+页型章+时间（高保真 ar-page-main：标题即正文 h1，
               不再重复渲染大标题行）；写入口按钮化靠右 -->
          <div class="wiki-reader__page-meta">
            <span class="wiki-reader__chip" :class="page.origin === 'manual' ? 'is-manual' : 'is-machine'">
              {{ page.origin === 'manual' ? t('artifacts.reader.manualChip') : t('artifacts.reader.machineChip') }}
            </span>
            <span class="wiki-reader__chip" :class="`is-${page.page_type}`">
              {{ pageTypeMeta(page.page_type)?.label ?? page.page_type }}
            </span>
            <span class="wiki-reader__page-time">{{ t('artifacts.reader.updatedAt', { time: formatTime(page.updated_at) }) }}</span>
            <el-button v-if="!editing" size="small" plain data-test="wiki-export-md"
              @click="exportMarkdown">{{ t('artifacts.reader.exportMd') }}</el-button>
            <span v-if="canWrite && !editing" class="wiki-reader__page-actions">
              <el-button
                size="small"
                plain
                data-test="wiki-edit-body"
                @click="startEditBody"
              >{{ t('artifacts.reader.editBody') }}</el-button>
              <el-button
                size="small"
                plain
                data-test="wiki-page-props"
                @click="openProps"
              >{{ t('artifacts.reader.pageProps') }}</el-button>
            </span>
          </div>

          <ul v-if="canWrite && page.diagnostics?.length" class="wiki-reader__diagnostics" data-test="wiki-page-diagnostics">
            <li v-for="(issue, index) in page.diagnostics" :key="index" :class="{ 'is-error': issue.severity === 'error' }">
              {{ issue.severity === 'error' ? t('artifacts.reader.diagError') : t('artifacts.reader.diagHint') }} · {{ issue.line ? t('artifacts.reader.linePrefix', { n: issue.line }) : '' }}{{ issue.message }}
            </li>
          </ul>
          <template v-if="editing">
            <div class="wiki-reader__edit-bar">
              <span class="wiki-reader__edit-addr">{{ t('artifacts.reader.editAddr', { key: selectedKey }) }}</span>
              <el-button size="small" :disabled="saving" data-test="wiki-cancel-edit" @click="editing = false">{{ t('common.cancel') }}</el-button>
              <el-button
                type="primary"
                size="small"
                :loading="saving"
                data-test="wiki-save-body"
                @click="saveBody"
              >{{ t('artifacts.reader.saveBody') }}</el-button>
            </div>
            <WikiBodyEditor ref="bodyEditor" v-model="editBody" :artifact-id="artifactId" :page-type="page.page_type"
              :defined="!!definitionFor(page.page_type)" :targets="sortedPages" :rows="16" class="wiki-reader__editor" />
          </template>
          <!-- 阅读模式（默认）：正文即排版（无内框），点击委托切页/复制切片 ID -->
          <article
            v-else
            class="wiki-reader__doc markdown-body"
            data-test="wiki-reader-body"
            v-html="pageHtml"
            @click="onContentClick"
          />
        </template>
        <EmptyState v-else :text="canWrite ? t('artifacts.reader.selectPageOrNew') : t('artifacts.reader.selectPage')" />
      </section>

      <aside v-if="page" class="wiki-reader__ctx">
        <!-- 近邻：以当前页为中心的力导向图（一阶出入；点击节点切页）。
             栏即画框（去内框），下缀一行读图说明压噪音。 -->
        <section class="wiki-reader__ctx-block">
          <div class="wiki-reader__ctx-head">
            <span class="wiki-reader__ctx-label">{{ t('artifacts.reader.graph') }}</span>
            <span class="wiki-reader__ctx-stat">{{ t('artifacts.reader.firstOrder', { n: neighborhood.totals.input1 + neighborhood.totals.output1 }) }}</span>
          </div>
          <div class="wiki-reader__graph" data-test="wiki-reader-graph">
            <WikiGraphCanvas
              v-if="neighborhood.nodes.length > 1"
              :option="graphOption"
              @node-click="key => goToKey(key)"
            />
            <p v-else class="wiki-reader__none">{{ t('artifacts.reader.noLinks') }}</p>
          </div>
          <p class="wiki-reader__ctx-legend">{{ t('artifacts.reader.graphLegend') }}</p>
        </section>

        <section class="wiki-reader__ctx-block">
          <div class="wiki-reader__ctx-head">
            <span class="wiki-reader__ctx-label">{{ t('artifacts.reader.provenance') }}</span>
            <span class="wiki-reader__ctx-stat">{{ t('artifacts.reader.groupCount', { n: provenanceViews.length }) }}</span>
          </div>
          <div
            v-for="(item, index) in provenanceViews"
            :key="`prov-${index}`"
            class="wiki-reader__prov"
            data-test="wiki-reader-provenance"
          >
            <div class="wiki-reader__prov-main">
              <span class="wiki-reader__prov-kb" :title="item.kbId">{{ item.kbId }}</span>
              <span class="wiki-reader__prov-count">{{ t('artifacts.reader.unitCount', { n: item.unitIds.length }) }}</span>
            </div>
            <p class="wiki-reader__prov-snap" :title="item.snapshotId">{{ t('artifacts.reader.snapshot', { id: shortId(item.snapshotId) }) }}</p>
            <ul v-if="item.unitIds.length" class="wiki-reader__prov-units">
              <li v-for="unitId in item.unitIds" :key="unitId">
                <button
                  type="button"
                  class="wiki-reader__prov-unit"
                  data-test="wiki-reader-prov-unit"
                  :title="t('artifacts.reader.viewUnit', { id: unitId })"
                  @click="openUnitSource(unitId)"
                >{{ shortId(unitId) }}</button>
              </li>
            </ul>
            <p v-for="extra in item.extra" :key="extra" class="wiki-reader__prov-extra">{{ extra }}</p>
          </div>
          <p v-if="provenanceViews.length === 0" class="wiki-reader__none">{{ t('artifacts.reader.noProvenance') }}</p>
        </section>
      </aside>
      </div>
    </template>

    <!-- 页面属性（结构化字段归口：标题/页型/序号/别名/标签/frontmatter JSON） -->
    <el-dialog v-model="propsVisible" :title="propsIsNew ? t('artifacts.reader.newPageTitle') : t('artifacts.reader.pageProps')"
      :width="propsIsNew ? 'min(850px, 94vw)' : '620px'" @opened="focusPropertyIssue">
      <el-form ref="propertyFields" label-width="130px">
        <el-form-item :label="t('artifacts.reader.title')">
          <el-input v-model="propsForm.title" data-test="wiki-title" />
        </el-form-item>
        <el-form-item :label="t('artifacts.reader.pageType')" data-wiki-field="page_type">
          <el-select v-model="propsForm.pageType" data-test="wiki-page-type">
            <el-option v-for="t in pageTypeOptions" :key="t.value" :value="t.value" :label="t.label" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="propsIsNew" :label="t('artifacts.reader.pageKeyOptional')">
          <el-input v-model="propsForm.pageKey" :placeholder="t('artifacts.reader.pageKeyPlaceholder')" data-test="wiki-page-key" />
        </el-form-item>
        <el-form-item :label="t('artifacts.reader.ordinal')">
          <el-input-number v-model="propsForm.ordinal" :min="0" data-test="wiki-ordinal" />
        </el-form-item>
        <el-form-item :label="t('artifacts.reader.aliases')" data-wiki-field="aliases">
          <el-input v-model="propsForm.aliases" data-test="wiki-aliases" />
        </el-form-item>
        <el-form-item :label="t('artifacts.reader.tags')" data-wiki-field="tags">
          <el-input v-model="propsForm.tags" data-test="wiki-tags" />
        </el-form-item>
        <el-alert
          v-if="requiredKeys.length > 0"
          type="warning"
          :closable="false"
          :title="t('artifacts.reader.requiredAlert', { keys: requiredKeys.join('、') })"
        />
        <el-form-item v-for="field in metadataFields" :key="field.key" :label="field.name" :required="field.required"
          :data-wiki-field="field.key">
          <div class="wiki-reader__metadata-control">
            <el-select v-if="field.type === 'boolean'" :model-value="booleanField(field.key)"
              clearable :placeholder="t('artifacts.reader.unfilled')" @update:model-value="(value: string) => setMetadata(field.key, value ? value === 'true' : undefined)">
              <el-option :label="t('artifacts.reader.yes')" value="true" />
              <el-option :label="t('artifacts.reader.no')" value="false" />
            </el-select>
            <el-select v-else-if="field.type === 'enum'" :model-value="textField(field.key)" clearable
              :placeholder="t('artifacts.reader.select')" @update:model-value="(value: string) => setMetadata(field.key, value || undefined)">
              <el-option v-for="option in field.options" :key="option" :label="option" :value="option" />
            </el-select>
            <el-input-number v-else-if="field.type === 'number'" :model-value="numberField(field.key)"
              @update:model-value="(value: number | undefined) => setMetadata(field.key, value ?? undefined)" />
            <el-input v-else :model-value="textField(field.key)"
              @update:model-value="(value: string) => setMetadata(field.key, value)" />
            <small v-if="field.description">{{ field.description }}</small>
            <small v-if="!propsIsNew && fieldIssue(field.key)" class="wiki-reader__json-error">{{ fieldIssue(field.key) }}</small>
          </div>
        </el-form-item>
        <el-form-item :label="t('artifacts.reader.advancedJson')" data-wiki-field="advanced">
          <el-input
            v-model="frontmatterJson"
            type="textarea"
            :rows="6"
            class="wiki-reader__json"
            data-test="wiki-frontmatter-json"
          />
          <p v-if="!frontmatterValid" class="wiki-reader__json-error" data-test="wiki-json-error">
            {{ t('artifacts.reader.jsonInvalid') }}
          </p>
        </el-form-item>
      </el-form>
      <WikiBodyEditor v-if="propsVisible && propsIsNew" v-model="newBody" :artifact-id="artifactId"
        :page-type="propsForm.pageType" :defined="!!definitionFor(propsForm.pageType)"
        :targets="sortedPages" :can-propose-type="!!schemaView?.editable" @propose-type="defineTypeFromOutline" />
      <template #footer>
        <el-button v-if="editable && !propsIsNew && page" type="danger" text :disabled="saving"
          data-test="wiki-page-delete" @click="removePage(page)">{{ t('artifacts.reader.deletePage') }}</el-button>
        <el-button @click="propsVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button
          type="primary"
          :loading="saving"
          :disabled="!frontmatterValid"
          data-test="wiki-props-save"
          @click="saveProps"
        >{{ propsIsNew ? t('artifacts.reader.createPage') : t('artifacts.reader.saveProps') }}</el-button>
      </template>
    </el-dialog>

    <!-- Q01 溯源回原文弹层：unit-source 原文截读（≤500 字） -->
    <el-dialog
      v-model="unitSourceVisible"
      :title="t('artifacts.reader.unitSourceTitle')"
      width="540px"
      data-test="wiki-unit-source-dialog"
    >
      <div v-loading="unitSourceLoading" class="wiki-reader__src-body">
        <template v-if="unitSource">
          <p class="wiki-reader__src-meta">
            {{ t('artifacts.reader.unitSourceMeta', { unit: unitSource.unit_id, kb: unitSource.kb_id, snapshot: unitSource.snapshot_id }) }}<template v-if="unitSource.section_ref">
              {{ t('artifacts.reader.sectionRef', { ref: unitSource.section_ref }) }}</template>
          </p>
          <p class="wiki-reader__src-text">{{ unitSource.content_text }}</p>
          <p class="wiki-reader__src-hint">{{ t('artifacts.reader.srcHint') }}</p>
        </template>
        <p
          v-else-if="unitSourceError"
          class="wiki-reader__src-error"
          data-test="wiki-unit-source-error"
        >{{ unitSourceError }}</p>
        <p v-else class="wiki-reader__src-hint">{{ t('common.loading') }}</p>
      </div>
      <template #footer>
        <el-button
          v-if="unitSource?.kb_id"
          data-test="wiki-unit-source-kb-link"
          @click="goKb"
        >{{ t('artifacts.reader.viewInKb') }}</el-button>
        <el-button @click="unitSourceVisible = false">{{ t('artifacts.reader.close') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import type { ComponentPublicInstance } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Loading, Search } from '@element-plus/icons-vue'
import type { EChartsOption } from 'echarts'

import { useArtifactsApi } from '@/api/artifacts'
import { apiErrorDetail } from '@/api/proxyClient'
import { t } from '@/locales/t'
import EmptyState from '@/components/common/EmptyState.vue'
import WikiGraphCanvas from './WikiGraphCanvas.vue'
import WikiBodyEditor from './WikiBodyEditor.vue'
import WikiDirectoryTree from './WikiDirectoryTree.vue'
import { legacyTocNodes, newTocGroup, tocLeaves } from '@/utils/wikiToc'
import { extractWikiNavTarget, extractWikiSrcUnit, renderWikiMarkdown } from '@/utils/markdown'
import { buildWikiNeighborhood } from '@/utils/wikiGraph'
import type {
  WikiLink,
  WikiPage,
  WikiDiagnostic,
  WikiPageMeta,
  WikiPageType,
  WikiPageTypeDefinition,
  WikiBlockDefinition,
  WikiSchemaEnvelope,
  WikiSearchHit,
  WikiTocLeaf,
  WikiTreeNode,
  WikiUnitSource,
} from '@/types/artifacts'

/** Built-in labels for a reader connected to a server without the schema endpoint. */
const BUILTIN_PAGE_TYPES = computed(() => [
  { value: 'topic', label: t('artifacts.reader.typeTopic'), tag: 'primary' },
  { value: 'glossary', label: t('artifacts.reader.typeGlossary'), tag: 'success' },
  { value: 'contradiction', label: t('artifacts.reader.typeContradiction'), tag: 'danger' },
  { value: 'open_question', label: t('artifacts.reader.typeOpenQuestion'), tag: 'warning' },
])

const pageTypeDefinitions = ref<WikiPageTypeDefinition[] | null>(null)
const schemaView = ref<WikiSchemaEnvelope | null>(null)
const pageTypeOptions = computed(() => pageTypeDefinitions.value?.map(definition => ({
  value: definition.key,
  label: definition.name,
})) ?? BUILTIN_PAGE_TYPES.value)

/** 专页必填 frontmatter 键（63号 §4.3，与后端 _validate_frontmatter 同表）。 */
const REQUIRED_FM: Partial<Record<WikiPageType, string[]>> = {
  contradiction: ['claim_a', 'claim_b', 'severity（low|medium|high）'],
  open_question: ['question（以 ? 或 ？ 结尾）', 'priority'],
  glossary: ['term'],
}

/** 溯源条目视图模型（provenance 结构宽松——字段缺失/未知结构一律容错降级显示）。 */
interface ProvenanceView {
  kbId: string
  snapshotId: string
  unitIds: string[]
  extra: string[]
}

const props = withDefaults(defineProps<{
  artifactId: string
  /** 设计态（owner/editor）：读 draft + 开写入口（编辑正文/页面属性/新建/删除/目录拖拽）。 */
  canWrite?: boolean
  /** 乐观锁令牌（artifact.updated_at）——页面/目录写操作随请求携带。 */
  expectedUpdatedAt?: string
  revision?: number
}>(), { canWrite: false })

const emit = defineEmits<{ changed: [] }>()

const api = useArtifactsApi()
const router = useRouter()

const loading = ref(false)
const pageLoading = ref(false)
const loadFailedText = ref('')
const pages = ref<WikiPageMeta[]>([])
const selectedKey = ref('')
const page = ref<WikiPage | null>(null)
/** 全量引用（近邻图数据源；draft 口径随 canWrite）。 */
const allLinks = ref<WikiLink[]>([])
const tocNodes = ref<WikiTreeNode<WikiTocLeaf>[]>([])
/** 目录乐观锁令牌（GET draft 的 updated_at；PUT 携带）。 */
let tocUpdatedAt: string | undefined
const tocDirty = ref(false)
const tocSaving = ref(false)
const directoryRail = ref<HTMLElement | null>(null)

// ── 检索（63号批次4）──
const searchQuery = ref('')
const searchResults = ref<WikiSearchHit[]>([])
const searchLoading = ref(false)
const searchDone = ref(false)
let searchEpoch = 0

// ── 正文编辑（设计态）──
const editing = ref(false)
const bodyEditor = ref<InstanceType<typeof WikiBodyEditor> | null>(null)
const editBody = ref('')
const newBody = ref('')
let schemaWriteToken: string | undefined
const saving = ref(false)

// ── 页面属性弹窗（设计态）──
const propsVisible = ref(false)
const propertyFields = ref<ComponentPublicInstance | null>(null)
const targetedField = ref('')
const propsIsNew = ref(false)
const propsForm = ref({ title: '', pageType: 'topic' as WikiPageType, pageKey: '', aliases: '', tags: '', ordinal: 1 })
const frontmatterJson = ref('{}')

const editable = computed(() => props.canWrite)
const readView = computed(() => props.revision === undefined ? { draft: editable.value } : { revision: props.revision })

const sortedPages = computed(() =>
  [...pages.value].sort((a, b) => a.ordinal - b.ordinal || a.page_key.localeCompare(b.page_key)))

const pageByKey = computed(() => new Map(pages.value.map(item => [item.page_key, item])))
const missingTocNodes = computed(() => tocLeaves<WikiTocLeaf>(tocNodes.value).filter(leaf => !pageByKey.value.has(leaf.page_key)))

/** 正文 HTML（renderWikiMarkdown：站内双链/溯源角标标记 → marked → DOMPurify）。 */
const pageHtml = computed(() => (page.value ? renderWikiMarkdown(page.value.body_md ?? '') : ''))

const provenanceViews = computed<ProvenanceView[]>(() => toProvenanceViews(page.value?.provenance))

/** 近邻模型：当前页为中心的一阶出入（二阶计数折在节点标签上）。 */
const neighborhood = computed(() =>
  buildWikiNeighborhood(pages.value, allLinks.value, selectedKey.value || undefined))

const emptyText = computed(() => {
  if (loading.value) return t('artifacts.reader.loadingPages')
  if (loadFailedText.value) return t('artifacts.reader.pagesLoadFailed', { text: loadFailedText.value })
  if (editable.value) return t('artifacts.reader.emptyEditable')
  return t('artifacts.reader.emptyRuntime')
})

/** JSON 区解析：空串视为 {}；非对象/数组/解析失败 → null（禁保存）。 */
const parsedFrontmatter = computed<Record<string, unknown> | null>(() => {
  if (!frontmatterJson.value.trim()) return {}
  try {
    const parsed: unknown = JSON.parse(frontmatterJson.value)
    if (parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>
    }
    return null
  } catch {
    return null
  }
})

const frontmatterValid = computed(() => parsedFrontmatter.value !== null)
const definitionFor = (key: string) => pageTypeDefinitions.value?.find(definition => definition.key === key)
const metadataFields = computed(() => definitionFor(propsForm.value.pageType)?.metadata_fields ?? [])
const fieldIssue = (key: string) => page.value?.diagnostics?.find(issue => issue.field_key === key)?.message
function textField(key: string) {
  const value = parsedFrontmatter.value?.[key]
  return typeof value === 'string' ? value : ''
}
function booleanField(key: string) {
  const value = parsedFrontmatter.value?.[key]
  return typeof value === 'boolean' ? String(value) : ''
}
function numberField(key: string) {
  const value = parsedFrontmatter.value?.[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}
function setMetadata(key: string, value: unknown) {
  if (!parsedFrontmatter.value) return
  const next = { ...parsedFrontmatter.value }
  if (value === undefined) delete next[key]
  else next[key] = value
  frontmatterJson.value = JSON.stringify(next, null, 2)
}
const requiredKeys = computed(() => {
  const key = propsForm.value.pageType
  const fields = pageTypeDefinitions.value?.find(definition => definition.key === key)?.metadata_fields
  return fields?.filter(field => field.required).map(field => field.key) ?? REQUIRED_FM[key] ?? []
})

// ── 近邻图 option（紧凑变体：标题标签卡+类型描边；色值与图谱面板同源） ──

const TYPE_COLORS: Record<string, string> = {
  topic: '#0891b2',
  glossary: '#10b981',
  contradiction: '#ef4444',
  open_question: '#f59e0b',
}
const BROKEN_COLOR = '#b45309'
const ACCENT = '#0891b2'
const TEXT_PRIMARY = '#0f172a'
const TEXT_TERTIARY = '#94a3b8'

const graphOption = computed<EChartsOption>(() => ({
  tooltip: {
    trigger: 'item',
    backgroundColor: '#ffffff',
    borderColor: '#e2e8f0',
    borderWidth: 1,
    padding: [6, 9],
    textStyle: { color: TEXT_PRIMARY, fontSize: 11.5 },
    formatter: (params: unknown) => {
      const p = params as { dataType?: string; data?: { pageTitle?: string; typeLabel?: string; outCount?: number; inCount?: number; isBroken?: boolean } }
      if (p.dataType !== 'node' || !p.data?.pageTitle) return ''
      return p.data.isBroken
        ? `${p.data.pageTitle}<br/>${t('artifacts.reader.brokenTarget')}`
        : `<b>${p.data.pageTitle}</b><br/>${t('artifacts.reader.nodeStats', { type: p.data.typeLabel ?? '', out: p.data.outCount ?? 0, in: p.data.inCount ?? 0 })}`
    },
  },
  series: [{
    type: 'graph',
    layout: 'force',
    roam: true,
    draggable: true,
    force: { repulsion: 230, gravity: 0.14, edgeLength: [46, 100], friction: 0.06 },
    label: {
      position: 'right',
      fontSize: 11,
      color: TEXT_PRIMARY,
      backgroundColor: '#ffffff',
      borderWidth: 1,
      borderRadius: 5,
      padding: [3, 6],
      rich: {
        title: { fontSize: 11, color: TEXT_PRIMARY, lineHeight: 15, align: 'left' },
        badge: {
          fontSize: 9.5, color: ACCENT, backgroundColor: 'rgba(8, 145, 178, 0.10)',
          padding: [0, 3], borderRadius: 3, lineHeight: 15, align: 'left',
        },
      },
    },
    emphasis: {
      focus: 'adjacency',
      itemStyle: { shadowBlur: 8, shadowColor: 'rgba(15, 23, 42, 0.16)' },
      label: { borderColor: ACCENT },
    },
    edgeSymbol: ['none', 'arrow'],
    edgeSymbolSize: 6,
    data: neighborhood.value.nodes.map(node => {
      const color = node.isBroken ? BROKEN_COLOR : TYPE_COLORS[node.pageType] ?? ACCENT
      const isCenter = node.role === 'center'
      const badge = node.folded && node.folded.count > 0 ? ` {badge|+${node.folded.count}}` : ''
      return {
        id: node.id,
        key: node.id,
        name: node.label,
        x: node.position.x / 1.6,   // 紧凑列位（窄栏缩距）
        y: node.position.y / 1.6,
        fixed: isCenter,
        symbolSize: isCenter ? 13 : 8,
        itemStyle: {
          color: isCenter ? ACCENT : '#ffffff',
          borderColor: color,
          borderWidth: isCenter ? 4 : 2,
          borderOpacity: isCenter ? 0.3 : 1,
        },
        label: {
          position: isCenter ? 'bottom' : node.role.startsWith('input') ? 'left' : 'right',
          borderColor: color,
          borderType: node.isBroken ? 'dashed' : 'solid',
          formatter: `{title|${node.label}}${badge}`,
        },
        pageTitle: node.label,
        typeLabel: node.typeLabel,
        outCount: node.outCount,
        inCount: node.inCount,
        isBroken: node.isBroken,
      }
    }),
    links: neighborhood.value.edges.map(edge => ({
      source: edge.source,
      target: edge.target,
      lineStyle: {
        color: edge.isBroken ? '#d97706' : TEXT_TERTIARY,
        width: 1.2,
        opacity: 0.7,
        curveness: 0.18,
        type: edge.isBroken ? 'dashed' : 'solid',
      },
    })),
  }],
}))

onMounted(loadPages)

/** 页面清单 + 全量引用 + 目录 + 首选页（draft 口径随 canWrite）。 */
async function loadPages(): Promise<void> {
  loading.value = true
  loadFailedText.value = ''
  try {
    const artifactId = props.artifactId
    const view = readView.value
    const [envelope, linksEnv, schema] = await Promise.all([
      api.listWikiPages(artifactId, view),
      api.listWikiLinks(artifactId, view),
      (async () => {
        try { return await api.getWikiSchema(artifactId, view) } catch { return null }
      })(),
    ])
    if (artifactId !== props.artifactId) return
    pages.value = envelope.pages
    allLinks.value = linksEnv.links
    schemaView.value = schema && schema.revision === envelope.revision ? schema : null
    pageTypeDefinitions.value = schemaView.value?.schema.page_types ?? null
    await loadToc()
    const nextPageKey = pageByKey.value.has(selectedKey.value) ? selectedKey.value :
      tocLeaves<WikiTocLeaf>(tocNodes.value).find(leaf => pageByKey.value.has(leaf.page_key))?.page_key
    if (nextPageKey) {
      await selectPage(nextPageKey)
    } else {
      selectedKey.value = ''
      page.value = null
    }
  } catch (error) {
    pages.value = []
    page.value = null
    loadFailedText.value = await apiErrorDetail(error)
  } finally {
    loading.value = false
  }
}

/** 目录加载：运行态（draft=false）展示用；设计态（draft=true）另存编辑模型。 */
function visibleToc(nodes: WikiTreeNode<WikiTocLeaf>[]): WikiTreeNode<WikiTocLeaf>[] {
  const seen = new Set<string>()
  function visit(items: WikiTreeNode<WikiTocLeaf>[]): WikiTreeNode<WikiTocLeaf>[] {
    const visible: WikiTreeNode<WikiTocLeaf>[] = []
    for (const item of items) {
      if (item.type === 'group') visible.push({ ...item, children: visit(item.children) })
      else if ((editable.value || pageByKey.value.has(item.page_key)) && !seen.has(item.page_key)) {
        seen.add(item.page_key)
        visible.push(item)
      }
    }
    return visible
  }
  const tree = visit(nodes)
  const rest = sortedPages.value.filter(meta => !seen.has(meta.page_key)).map(({ page_key }, index) => ({
    type: 'page' as const, node_id: 'unplaced-page-' + index, page_key,
  }))
  if (rest.length === 0) return tree
  if (tree.length === 0) return rest
  return [...tree, { type: 'group', node_id: 'unplaced-group-' + rest[0].node_id,
    title: editable.value ? t('artifacts.reader.unplacedEditable') : t('artifacts.reader.unplacedRuntime'), children: rest }]
}

async function loadToc(): Promise<void> {
  const artifactId = props.artifactId
  try {
    const snap = await api.getWikiToc(artifactId, readView.value)
    if (artifactId !== props.artifactId) return
    tocNodes.value = visibleToc(snap.nodes ?? legacyTocNodes(snap.sections ?? []))
    tocUpdatedAt = snap.updated_at
  } catch {
    if (artifactId !== props.artifactId) return
    tocNodes.value = visibleToc([])
    tocUpdatedAt = undefined
  }
  resetTocBaseline()
}

let tocBaseline = ''
function resetTocBaseline(): void {
  tocBaseline = JSON.stringify(tocNodes.value)
  tocDirty.value = false
}

function markTocDirty(): void {
  tocDirty.value = JSON.stringify(tocNodes.value) !== tocBaseline
}

function addDirectoryGroup(): void {
  tocNodes.value.push(newTocGroup<WikiTocLeaf>(t('artifacts.reader.newGroup')))
  markTocDirty()
}

function removeMissingNode(nodeId: string): void {
  function remove(nodes: WikiTreeNode<WikiTocLeaf>[]): WikiTreeNode<WikiTocLeaf>[] {
    return nodes.filter(node => node.node_id !== nodeId)
      .map(node => node.type === 'group' ? { ...node, children: remove(node.children) } : node)
  }
  tocNodes.value = remove(tocNodes.value)
  markTocDirty()
}

async function saveToc(): Promise<void> {
  tocSaving.value = true
  try {
    const resp = await api.saveWikiToc(props.artifactId, {
      format_version: 2,
      nodes: tocNodes.value,
      ...(tocUpdatedAt ? { expected_updated_at: tocUpdatedAt } : {}),
    })
    tocUpdatedAt = resp.updated_at
    resetTocBaseline()
    ElMessage.success(t('artifacts.reader.tocSaved'))
  } catch (error) {
    if (isStale(error)) {
      ElMessage.error(t('artifacts.reader.tocStale'))
      await loadToc()
    } else {
      ElMessage.error(`${t('artifacts.reader.saveTocFailed')}：${await apiErrorDetail(error)}`)
    }
  } finally {
    tocSaving.value = false
  }
}

// ── 页面选择/加载 ──

/** 选中并加载一页；过期响应（选中已被覆盖）丢弃。 */
async function selectPage(pageKey: string): Promise<void> {
  selectedKey.value = pageKey
  editing.value = false
  pageLoading.value = true
  try {
    const loaded = await api.getWikiPage(props.artifactId, pageKey, readView.value)
    if (selectedKey.value !== pageKey) return
    page.value = loaded
  } catch (error) {
    if (selectedKey.value === pageKey) {
      ElMessage.error(`${t('artifacts.reader.loadPageFailed')}：${await apiErrorDetail(error)}`)
    }
  } finally {
    pageLoading.value = false
  }
}

// ── 正文编辑（设计态）──

function startEditBody(): void {
  editBody.value = page.value?.body_md ?? ''
  editing.value = true
}

async function locateDiagnostic(issue: WikiDiagnostic): Promise<void> {
  if (!editable.value) return
  if (issue.node_id || issue.code === 'toc_invalid_shape') {
    if (!issue.node_id) tocDirty.value = true
    await nextTick()
    const rail = directoryRail.value
    const target = issue.node_id
      ? [...(rail?.querySelectorAll<HTMLElement>('[data-missing-node]') ?? [])]
        .find(item => item.dataset.missingNode === issue.node_id)
      : rail?.querySelector<HTMLElement>('[data-test="wiki-toc-save"]')
    const scrollTarget = target ?? rail
    scrollTarget?.scrollIntoView?.({ block: 'center' })
    target?.focus({ preventScroll: true })
    return
  }
  if (!issue.page_key) return
  if (page.value?.page_key !== issue.page_key) await selectPage(issue.page_key)
  if (page.value?.page_key !== issue.page_key || selectedKey.value !== issue.page_key) return
  if (issue.field_key || issue.code === 'invalid_page_type' || issue.code === 'invalid_frontmatter') {
    openProps()
    targetedField.value = issue.field_key ?? (issue.code === 'invalid_page_type' ? 'page_type' : 'advanced')
    await focusPropertyIssue()
  } else {
    if (!editing.value) startEditBody()
    await nextTick()
    await bodyEditor.value?.focusDiagnostic(issue)
  }
}

async function exportMarkdown() {
  const current = page.value
  if (!current) return
  try {
    const markdown = await api.downloadWikiMarkdown(props.artifactId, current.page_key, readView.value)
    const url = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown;charset=utf-8' }))
    try {
      const link = document.createElement('a')
      link.href = url
      link.download = current.title.replace(/[\\/:*?"<>|\s]+$/g, '').replace(/[\\/:*?"<>|]/g, '-') + '.md'
      link.click()
    } finally {
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    }
  } catch (error) {
    ElMessage.error(await apiErrorDetail(error))
  }
}

/** 保存正文：整页 upsert（属性沿用当前值）——保存后后端记人工修订。 */
async function saveBody(): Promise<void> {
  if (!page.value) return
  saving.value = true
  try {
    const saved = await api.upsertWikiPage(props.artifactId, selectedKey.value, {
      title: page.value.title,
      page_type: page.value.page_type,
      frontmatter: page.value.frontmatter ?? {},
      body_md: editBody.value,
      ordinal: page.value.ordinal,
      expected_updated_at: props.expectedUpdatedAt,
    })
    saved.diagnostics?.some(issue => issue.severity === 'error')
      ? ElMessage.warning(t('artifacts.reader.bodyDraftWarn'))
      : ElMessage.success(t('artifacts.reader.bodySaved'))
    editing.value = false
    emit('changed')
    await loadPages()
  } catch (error) {
    staleOrError(error, t('artifacts.reader.saveBodyFailed'))
  } finally {
    saving.value = false
  }
}

// ── 页面属性/新建/删除（设计态；口径=原 WikiEditorPanel） ──

function openProps(): void {
  if (!page.value) return
  targetedField.value = ''
  propsIsNew.value = false
  const fm = page.value.frontmatter ?? {}
  propsForm.value = {
    title: page.value.title,
    pageType: page.value.page_type,
    pageKey: page.value.page_key,
    aliases: toCsv(fm.aliases),
    tags: toCsv(fm.tags),
    ordinal: page.value.ordinal,
  }
  frontmatterJson.value = JSON.stringify(fm, null, 2)
  propsVisible.value = true
}

async function focusPropertyIssue(): Promise<void> {
  if (!targetedField.value) return
  await nextTick()
  const form = propertyFields.value?.$el as HTMLElement | undefined
  const controls = [...(form?.querySelectorAll<HTMLElement>('[data-wiki-field]') ?? [])]
  const field = controls.find(control => control.dataset.wikiField === targetedField.value) ??
    controls.find(control => control.dataset.wikiField === 'advanced')
  field?.scrollIntoView?.({ block: 'center' })
  field?.querySelector<HTMLElement>('input, textarea, [tabindex="0"]')?.focus({ preventScroll: true })
}

function startNewPage(): void {
  targetedField.value = ''
  propsIsNew.value = true
  propsForm.value = { title: '', pageType: 'topic', pageKey: '', aliases: '', tags: '', ordinal: sortedPages.value.length + 1 }
  frontmatterJson.value = '{}'
  newBody.value = ''
  propsVisible.value = true
}

async function defineTypeFromOutline(blocks: WikiBlockDefinition[]) {
  const current = schemaView.value
  if (!current?.editable || !current.updated_at || saving.value) return
  let name: string
  try {
    const answer = await ElMessageBox.prompt(t('artifacts.reader.defineTypePrompt'), t('artifacts.reader.defineTypeTitle'), {
      inputValidator: value => !!value?.trim() && value.trim().length <= 120 || t('artifacts.reader.typeNameValidator'),
    })
    name = answer.value.trim()
  } catch {
    return
  }
  const occupied = new Set(current.schema.page_types.map(definition => definition.key))
  let index = occupied.size + 1
  while (occupied.has('custom-' + index)) index += 1
  const key = 'custom-' + index
  const artifactId = props.artifactId
  saving.value = true
  try {
    const saved = await api.saveWikiSchema(artifactId, {
      ...current.schema, page_types: [...current.schema.page_types, { key, name, blocks }],
    }, current.updated_at)
    if (artifactId !== props.artifactId) return
    schemaWriteToken = saved.artifact_updated_at
    schemaView.value = saved
    pageTypeDefinitions.value = saved.schema.page_types
    propsForm.value.pageType = key
    ElMessage.success(t('artifacts.reader.typeSaved'))
  } catch (error) {
    ElMessage.error(await apiErrorDetail(error))
  } finally {
    saving.value = false
  }
}

watch(propsVisible, visible => {
  if (!visible && schemaWriteToken) {
    schemaWriteToken = undefined
    emit('changed')
  }
})

async function removePage(meta: WikiPageMeta): Promise<void> {
  try {
    await ElMessageBox.confirm(
      t('artifacts.reader.deleteConfirm', { title: meta.title }),
      t('artifacts.reader.deletePage'), { type: 'warning' })
  } catch {
    return
  }
  saving.value = true
  try {
    await api.deleteWikiPage(props.artifactId, meta.page_key, props.expectedUpdatedAt)
    propsVisible.value = false
    ElMessage.success(t('artifacts.reader.deleted'))
    if (selectedKey.value === meta.page_key) selectedKey.value = ''
    emit('changed')
    await loadPages()
  } catch (error) {
    await staleOrError(error, t('artifacts.reader.deleteFailed'))
  } finally {
    saving.value = false
  }
}

/** 提交 frontmatter：JSON 区解析结果打底，aliases/tags 专属输入框覆盖同名键。 */
function buildFrontmatter(): Record<string, unknown> | null {
  const base = parsedFrontmatter.value
  if (base === null) return null
  return { ...base, aliases: splitCsv(propsForm.value.aliases), tags: splitCsv(propsForm.value.tags) }
}

/** 改名回写（对抗审查 HIGH 2026-11-13）：阅读面「标题即正文 h1」——改名时若
 *  旧正文首行 h1 恰为旧标题，同步替换，避免目录新标题/正文旧标题的不一致。 */
function retitleBody(bodyMd: string, oldTitle: string, newTitle: string): string {
  const escaped = oldTitle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return bodyMd.replace(new RegExp(`^#\\s*${escaped}\\s*(\\n|$)`), `# ${newTitle}$1`)
}

async function saveProps(): Promise<void> {
  const title = propsForm.value.title.trim()
  if (!title) {
    ElMessage.warning(t('artifacts.reader.titleRequired'))
    return
  }
  const frontmatter = buildFrontmatter()
  if (frontmatter === null) {
    ElMessage.warning(t('artifacts.reader.frontmatterInvalid'))
    return
  }
  const prev = propsIsNew.value ? null : page.value
  const bodyMd = !prev
    ? (newBody.value || `# ${title}\n\n${t('artifacts.reader.defaultBody')}`)
    : title === prev.title
      ? (prev.body_md ?? '')
      : retitleBody(prev.body_md ?? '', prev.title, title)
  const addressKey = propsIsNew.value ? (propsForm.value.pageKey.trim() || title) : selectedKey.value
  const explicitKey = propsForm.value.pageKey.trim()
  saving.value = true
  try {
    const saved = await api.upsertWikiPage(props.artifactId, addressKey, {
      title,
      page_type: propsForm.value.pageType,
      frontmatter,
      body_md: bodyMd,
      ordinal: propsForm.value.ordinal,
      ...(explicitKey ? { page_key: explicitKey } : {}),
      expected_updated_at: schemaWriteToken ?? props.expectedUpdatedAt,
    })
    saved.diagnostics?.some(issue => issue.severity === 'error')
      ? ElMessage.warning(t('artifacts.reader.pageDraftWarn'))
      : ElMessage.success(t('artifacts.reader.saved', { title: saved.title }))
    schemaWriteToken = undefined
    propsVisible.value = false
    emit('changed')
    await loadPages()
    await selectPage(saved.page_key)
  } catch (error) {
    staleOrError(error, t('artifacts.reader.saveFailed'), true)
  } finally {
    saving.value = false
  }
}

/** 409 stale → 提示刷新（emit changed 推进乐观锁）；frontmatter 422 转人读。 */
async function staleOrError(error: unknown, where: string, frontmatterAware = false): Promise<void> {
  if (isStale(error)) {
    ElMessage.error(t('artifacts.reader.staleRefreshed'))
    emit('changed')
    await loadPages()
    return
  }
  let message = await apiErrorDetail(error)
  if (frontmatterAware && message.startsWith('invalid_frontmatter:')) {
    message = t('artifacts.reader.frontmatterCheckFailed', {
      detail: message.slice('invalid_frontmatter:'.length) || t('artifacts.reader.invalidStructure'),
    })
  }
  ElMessage.error(`${where}：${message}`)
}

function isStale(error: unknown): boolean {
  const resp = (error as { response?: { status?: number; data?: { detail?: { code?: string } } } })
    ?.response
  return resp?.status === 409 && resp.data?.detail?.code === 'stale_artifact'
}

// ── 检索 ──

async function runSearch(): Promise<void> {
  const query = searchQuery.value.trim()
  if (!query) {
    resetSearch()
    return
  }
  const epoch = ++searchEpoch
  searchLoading.value = true
  try {
    const res = await api.searchWiki(props.artifactId, { q: query })
    if (epoch !== searchEpoch) return
    searchResults.value = res.results ?? []
    searchDone.value = true
    if (res.degraded_dense) {
      ElMessage.warning(t('artifacts.reader.denseDegraded'))
    }
  } catch (error) {
    if (epoch !== searchEpoch) return
    searchResults.value = []
    searchDone.value = false
    ElMessage.error(`${t('artifacts.reader.searchFailed')}：${await apiErrorDetail(error)}`)
  } finally {
    if (epoch === searchEpoch) searchLoading.value = false
  }
}

function resetSearch(): void {
  searchEpoch += 1
  searchLoading.value = false
  searchResults.value = []
  searchDone.value = false
}

watch(searchQuery, (value) => {
  if (!value) resetSearch()
})

/** 制品切换 → 检索/目录整体重置。 */
watch(() => props.artifactId, () => {
  searchQuery.value = ''
  resetSearch()
  tocNodes.value = []
  tocUpdatedAt = undefined
})

/** 正文点击委托：双链切页，独立来源条目打开切片，行内角标复制切片 ID。 */
function onContentClick(event: MouseEvent): void {
  const navKey = extractWikiNavTarget(event.target)
  if (navKey !== null) {
    event.preventDefault()
    goToKey(navKey)
    return
  }
  const unitId = extractWikiSrcUnit(event.target)
  if (unitId !== null) {
    event.preventDefault()
    if (event.target instanceof Element && event.target.closest('button.wiki-src-entry')) {
      void openUnitSource(unitId)
    } else {
      void copyUnitId(unitId)
    }
  }
}

/** 双链目标解析：page_key 直配 → aliases 命中；未命中提示。 */
function goToKey(key: string): void {
  const target = pages.value.find(p => p.page_key === key)
    ?? pages.value.find(p => p.aliases.includes(key))
  if (!target) {
    if (neighborhood.value.nodes.some(n => n.id === key && n.isBroken)) {
      ElMessage.warning(t('artifacts.reader.brokenLink'))
    } else {
      ElMessage.warning(t('artifacts.reader.targetMissing'))
    }
    return
  }
  if (target.page_key !== selectedKey.value) void selectPage(target.page_key)
}

/** 溯源角标：复制切片 ID。 */
async function copyUnitId(unitId: string): Promise<void> {
  const clipboard = (navigator as Navigator & {
    clipboard?: { writeText(text: string): Promise<void> }
  }).clipboard
  if (!clipboard?.writeText) {
    ElMessage.info(t('artifacts.reader.unitId', { id: unitId }))
    return
  }
  try {
    await clipboard.writeText(unitId)
    ElMessage.success(t('artifacts.reader.unitIdCopied'))
  } catch {
    ElMessage.info(t('artifacts.reader.unitId', { id: unitId }))
  }
}

// ── Q01 溯源回原文 ──

const unitSourceVisible = ref(false)
const unitSourceLoading = ref(false)
const unitSource = ref<WikiUnitSource | null>(null)
const unitSourceError = ref('')
let unitSourceEpoch = 0

async function openUnitSource(unitId: string): Promise<void> {
  const epoch = ++unitSourceEpoch
  unitSourceVisible.value = true
  unitSourceLoading.value = true
  unitSource.value = null
  unitSourceError.value = ''
  try {
    const loaded = props.revision === undefined && !editable.value
      ? await api.getWikiUnitSource(props.artifactId, unitId)
      : await api.getWikiUnitSource(props.artifactId, unitId, readView.value)
    if (epoch !== unitSourceEpoch) return
    unitSource.value = loaded
  } catch (error) {
    if (epoch !== unitSourceEpoch) return
    unitSourceError.value = await apiErrorDetail(error)
  } finally {
    if (epoch === unitSourceEpoch) unitSourceLoading.value = false
  }
}

function goKb(): void {
  const kbId = unitSource.value?.kb_id
  if (!kbId) return
  void router.push(`/kb/${kbId}`)
}

// ── 视图辅助 ──

/** provenance 宽松归一。 */
function toProvenanceViews(provenance: unknown): ProvenanceView[] {
  if (!Array.isArray(provenance)) return []
  return provenance.map(item => {
    if (item !== null && typeof item === 'object' && !Array.isArray(item)) {
      const record = item as Record<string, unknown>
      const unitIds = Array.isArray(record.unit_ids) ? record.unit_ids.map(String) : []
      const known = new Set(['kb_id', 'snapshot_id', 'unit_ids'])
      const extra = Object.entries(record)
        .filter(([key, value]) => !known.has(key) && (value === null || typeof value !== 'object'))
        .map(([key, value]) => `${key}=${String(value)}`)
      return {
        kbId: record.kb_id === undefined || record.kb_id === null ? '—' : String(record.kb_id),
        snapshotId: record.snapshot_id === undefined || record.snapshot_id === null
          ? '—' : String(record.snapshot_id),
        unitIds,
        extra,
      }
    }
    return { kbId: '—', snapshotId: '—', unitIds: [], extra: [String(item)] }
  })
}

function pageTypeMeta(pageType: WikiPageType | string) {
  return pageTypeOptions.value.find(t => t.value === pageType)
}

/** 切片 ID 短显（长 UUID 截断；title 悬浮全文，点击仍传全 ID）。 */
function shortId(id: string): string {
  return id.length > 14 ? `${id.slice(0, 12)}…` : id
}

function formatTime(value: string | null | undefined): string {
  return value ? value.replace('T', ' ').slice(0, 19) : '—'
}

function toCsv(value: unknown): string {
  return Array.isArray(value) ? value.map(String).join(', ') : ''
}

function splitCsv(value: string): string[] {
  return value.split(/[，,]/).map(v => v.trim()).filter(Boolean)
}

defineExpose({ reload: loadPages, selectPage, locateDiagnostic, currentPageKey: computed(() => selectedKey.value) })
</script>

<style scoped>
/* ── 一张壳卡三栏（高保真 ar-wiki）：发丝线分栏、左轨软底、正文即排版 ──
   设计方向：安静的阅读面——壳即容器，栏内不再各自包卡片；青色只作强调。 */
.wiki-reader__shell {
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr) 282px;
  min-height: 560px;
  border: 1px solid var(--kb-border, #e2e8f0);
  border-radius: 10px;
  background: var(--kb-bg-card, #fff);
  overflow: hidden;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

/* 左轨：目录（软底，可独立滚动） */
.wiki-reader__toc {
  display: flex; flex-direction: column; min-width: 0; min-height: 0;
  background: var(--kb-bg-card-hover, #f8fafc);
  border-right: 1px solid var(--kb-border-light, #f1f5f9);
}
.wiki-reader__rail-head {
  display: flex; align-items: baseline; justify-content: space-between;
  padding: 14px 12px 7px;
}
.wiki-reader__rail-label {
  font-size: 12px; font-weight: 600; letter-spacing: .5px;
  color: var(--kb-text-secondary, #64748b);
}
.wiki-reader__rail-count { font-size: 11px; color: var(--kb-text-tertiary, #94a3b8); }

.wiki-reader__search { padding: 0 10px 9px; }
.wiki-reader__search-go {
  border: 0; background: none; padding: 2px; cursor: pointer;
  display: inline-flex; color: var(--kb-text-tertiary, #94a3b8);
}
.wiki-reader__search-go:hover { color: var(--kb-accent, #0891b2); }
.wiki-reader__search-go:focus-visible {
  outline: 2px solid var(--kb-accent, #0891b2); outline-offset: 1px; border-radius: 4px;
}
.wiki-reader__search-go:disabled { cursor: default; opacity: .6; }
.wiki-reader__search-list {
  display: flex; flex-direction: column; gap: 2px; margin-top: 6px;
  max-height: 260px; overflow-y: auto;
}
.wiki-reader__search-hit {
  display: flex; flex-direction: column; gap: 2px; width: 100%;
  padding: 5px 8px; border-radius: 6px;
  background: none; cursor: pointer; text-align: left;
}
.wiki-reader__search-hit:hover { background: rgba(15, 23, 42, 0.05); }
.wiki-reader__search-hit-title {
  font-size: 12px; color: var(--kb-text-primary, inherit);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.wiki-reader__search-hit-snippet {
  font-size: 11px; color: var(--kb-text-tertiary);
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2;
  overflow: hidden;
}
.wiki-reader__search-none { margin: 6px 0 0; font-size: 11.5px; color: var(--kb-text-tertiary); }

.wiki-reader__toc-body {
  flex: 1; min-height: 0; overflow-y: auto;
  display: flex; flex-direction: column; gap: 6px;
  padding: 4px 8px 10px;
}

.wiki-reader__toc-body :deep(.directory-tree) {
  display: grid; gap: 2px; min-width: 0;
}
.wiki-reader__toc-body :deep(.directory-tree__row) {
  min-width: 0; min-height: 32px; gap: 3px; padding: 1px 2px; border-radius: 7px;
}
.wiki-reader__toc-body :deep(.directory-tree__row:has(> .directory-tree__toggle):hover) {
  background: var(--kb-bg-card, #fff);
}
.wiki-reader__toc-body :deep(.directory-tree__row > :is(input, strong)) {
  flex: 1; min-width: 0; padding: 3px 4px;
  font-size: 12.5px; font-weight: 650; line-height: 1.45;
  color: var(--kb-text-primary, #0f172a);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.wiki-reader__toc-body :deep(.directory-tree__row > input) {
  border: 1px solid transparent; border-radius: 5px; background: transparent;
}
.wiki-reader__toc-body :deep(.directory-tree__row > input:focus) {
  border-color: var(--kb-accent, #0891b2);
  background: var(--kb-bg-card, #fff); outline: none;
}
.wiki-reader__toc-body :deep(.directory-tree__toggle) {
  display: inline-grid; place-items: center; flex: 0 0 24px;
  width: 24px; height: 24px; padding: 0; border-radius: 5px;
  font-size: 0; color: var(--kb-text-secondary, #64748b);
}
.wiki-reader__toc-body :deep(.directory-tree__toggle::before) {
  content: ''; width: 5px; height: 5px;
  border-right: 1.5px solid currentColor; border-bottom: 1.5px solid currentColor;
  transform: rotate(-45deg);
}
.wiki-reader__toc-body :deep(.directory-tree__toggle[aria-expanded="true"]::before) {
  transform: translateY(-1px) rotate(45deg);
}
.wiki-reader__toc-body :deep(.directory-tree__toggle:hover) {
  color: var(--kb-accent, #0891b2);
  background: var(--kb-accent-soft, rgba(8, 145, 178, 0.08));
}
.wiki-reader__toc-body :deep(.directory-tree__toggle:focus-visible),
.wiki-reader__toc-item:focus-visible {
  outline: 2px solid var(--kb-accent, #0891b2); outline-offset: -2px;
}
.wiki-reader__toc-body :deep(.directory-tree__children) {
  margin-block: 1px 3px; margin-inline-start: 13px; padding-inline-start: 9px;
  border-inline-start-color: var(--kb-border, #e2e8f0);
}

.wiki-reader__toc-item {
  display: grid; flex: 1; min-width: 0;
  grid-template-columns: 12px minmax(0, 1fr); gap: 2px 8px;
  padding: 6px 7px; border: 1px solid transparent; border-radius: 7px;
  color: var(--kb-text-secondary, #64748b);
  background: none; cursor: pointer; text-align: left;
}
.wiki-reader__toc-item::before {
  content: ''; grid-column: 1; grid-row: 1 / span 2; align-self: start; margin-top: 2px;
  width: 10px; height: 13px; border: 1px solid currentColor; border-radius: 2px;
  background: linear-gradient(currentColor, currentColor) center 4px / 4px 1px no-repeat,
    linear-gradient(currentColor, currentColor) center 7px / 4px 1px no-repeat;
}
.wiki-reader__toc-item:hover { background: var(--kb-bg-card, #fff); }
.wiki-reader__toc-item.is-active {
  color: var(--kb-accent, #0891b2);
  background: var(--kb-accent-soft, rgba(8, 145, 178, 0.08));
  box-shadow: inset 2px 0 0 var(--kb-accent, #0891b2);
}
.wiki-reader__toc-item.is-active .wiki-reader__toc-title {
  color: var(--kb-accent, #0891b2); font-weight: 600;
}
.wiki-reader__toc-title {
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2;
  font-size: 12.5px; line-height: 1.4; color: var(--kb-text-primary, #0f172a);
  overflow: hidden; overflow-wrap: anywhere;
}
.wiki-reader__toc-sub {
  font-size: 10.5px; line-height: 1.35; color: var(--kb-text-secondary, #64748b);
}
.wiki-reader__toc-add-section {
  border: 1px dashed var(--kb-border, #cbd5e1); border-radius: 6px;
  background: none; padding: 4px 8px; margin-top: 5px;
  color: var(--kb-text-tertiary, #94a3b8); font-size: 11.5px; cursor: pointer; text-align: center;
}
.wiki-reader__toc-add-section:hover { color: var(--kb-accent, #0891b2); border-color: var(--kb-accent, #0891b2); }

.wiki-reader__rail-foot {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 9px 12px;
  border-top: 1px solid var(--kb-border-light, #f1f5f9);
}
.wiki-reader__rail-new {
  border: 0; background: none; padding: 0; cursor: pointer;
  color: var(--kb-accent, #0891b2); font-size: 12px; font-weight: 600;
}
.wiki-reader__rail-new:hover { text-decoration: underline; }
.wiki-reader__rail-save {
  border: 1px solid var(--kb-accent-medium, rgba(8, 145, 178, 0.35)); background: none;
  border-radius: 5px; padding: 2px 10px; cursor: pointer;
  color: var(--kb-accent, #0891b2); font-size: 12px; font-weight: 600;
}
.wiki-reader__rail-save:disabled { opacity: 0.6; cursor: default; }

/* 中栏：阅读面（meta 一行 + 正文即排版，无内框） */
.wiki-reader__main { display: flex; flex-direction: column; min-width: 0; }
.wiki-reader__page-meta {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 11px 20px;
  border-bottom: 1px solid var(--kb-border-light, #f1f5f9);
}
.wiki-reader__chip {
  display: inline-flex; align-items: center;
  padding: 1px 9px; border-radius: 999px;
  font-size: 11px; line-height: 1.7;
}
.wiki-reader__chip.is-machine { background: var(--kb-bg-card-hover, #f1f5f9); color: var(--kb-text-secondary, #64748b); }
.wiki-reader__chip.is-manual { background: var(--kb-success-soft, rgba(16, 185, 129, 0.1)); color: var(--kb-success, #10b981); }
.wiki-reader__chip.is-topic { color: var(--kb-accent, #0891b2); background: var(--kb-accent-soft, rgba(8, 145, 178, 0.08)); }
.wiki-reader__chip.is-glossary { color: #10b981; background: rgba(16, 185, 129, 0.08); }
.wiki-reader__chip.is-contradiction { color: #ef4444; background: rgba(239, 68, 68, 0.08); }
.wiki-reader__chip.is-open_question { color: #f59e0b; background: rgba(245, 158, 11, 0.1); }
.wiki-reader__page-time { font-size: 11.5px; color: var(--kb-text-tertiary); }
.wiki-reader__page-actions { margin-left: auto; display: inline-flex; gap: 8px; }
.wiki-reader__page-actions .el-button + .el-button { margin-left: 0; }

.wiki-reader__edit-bar {
  display: flex; align-items: center; gap: 8px;
  margin: 12px 24px 8px; padding: 8px 12px;
  border-radius: 8px; border: 1px solid var(--kb-border-light, #f1f5f9);
  background: var(--kb-bg-card-hover, #f8fafc);
}
.wiki-reader__edit-addr { flex: 1; font-size: 12px; color: var(--kb-text-tertiary); }
.wiki-reader__edit-bar .el-button + .el-button { margin-left: 0; }
.wiki-reader__editor { margin: 0 24px 16px; }
.wiki-reader__diagnostics { margin: 4px 24px 12px; padding-left: 18px; color: var(--el-color-warning); font-size: 13px; }
.wiki-reader__diagnostics .is-error { color: var(--el-color-danger); }
.wiki-reader__metadata-control { display: grid; width: 100%; gap: 4px; }
.wiki-reader__toc-issues { display: grid; gap: 4px; margin: 4px 0 8px; }
.wiki-reader__toc-issues button { text-align: left; color: var(--el-color-danger); }
.wiki-reader__editor :deep(textarea) { font-family: Consolas, 'Microsoft YaHei', monospace; font-size: 12.5px; line-height: 1.8; }

.wiki-reader__doc { flex: 1; padding: 8px 24px 26px; overflow-wrap: anywhere; }
.wiki-reader__doc :deep(a[data-wiki-page]) { color: var(--kb-accent, #0891b2); cursor: pointer; }
.wiki-reader__doc :deep(sup.wiki-src) {
  color: var(--kb-text-tertiary); cursor: copy; font-size: 11px; margin: 0 1px;
}

/* 右轨：近邻图谱 + 溯源（栏即画框，发丝线分块） */
.wiki-reader__ctx {
  display: flex; flex-direction: column; min-width: 0;
  border-left: 1px solid var(--kb-border-light, #f1f5f9);
}
.wiki-reader__ctx-block { padding: 13px 14px 12px; }
.wiki-reader__ctx-block + .wiki-reader__ctx-block { border-top: 1px solid var(--kb-border-light, #f1f5f9); }
.wiki-reader__ctx-head {
  display: flex; align-items: baseline; justify-content: space-between;
  margin-bottom: 8px;
}
.wiki-reader__ctx-label {
  font-size: 12px; font-weight: 600; letter-spacing: .5px;
  color: var(--kb-text-secondary, #64748b);
}
.wiki-reader__ctx-stat { font-size: 11px; color: var(--kb-text-tertiary, #94a3b8); }
.wiki-reader__graph { height: 316px; }
.wiki-reader__graph :deep(.wiki-graph-canvas) { height: 316px; }
.wiki-reader__ctx-legend { margin: 4px 0 0; font-size: 11px; color: var(--kb-text-tertiary); }
.wiki-reader__none { margin: 24px 0; font-size: 12px; color: var(--kb-text-tertiary); text-align: center; }

.wiki-reader__prov + .wiki-reader__prov {
  margin-top: 8px; padding-top: 8px;
  border-top: 1px dashed var(--kb-border-light, #f1f5f9);
}
.wiki-reader__prov-main { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.wiki-reader__prov-kb {
  font-size: 12px; font-weight: 600; color: var(--kb-text-primary, inherit);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.wiki-reader__prov-count { font-size: 11px; color: var(--kb-accent, #0891b2); flex-shrink: 0; }
.wiki-reader__prov-snap {
  margin: 2px 0 0; font-size: 10.5px; color: var(--kb-text-tertiary);
  font-family: 'SF Mono', 'Cascadia Code', Consolas, monospace;
  overflow-wrap: anywhere;
}
.wiki-reader__prov-units {
  margin: 6px 0 0; padding: 0; list-style: none;
  display: flex; flex-wrap: wrap; gap: 3px 9px;
}
.wiki-reader__prov-unit {
  border: none; padding: 0; background: none; cursor: pointer;
  color: var(--kb-accent, #0891b2); font-size: 11px;
  font-family: 'SF Mono', 'Cascadia Code', Consolas, monospace;
  text-decoration: underline dotted;
}
.wiki-reader__prov-unit:hover { opacity: 0.8; }
.wiki-reader__prov-extra { margin: 3px 0 0; font-size: 10.5px; color: var(--kb-text-tertiary); overflow-wrap: anywhere; }

.wiki-reader__json :deep(textarea) { font-family: monospace; }
.wiki-reader__json-error { margin: 6px 0 0; font-size: 12px; color: var(--el-color-danger, #f56c6c); }
.wiki-reader__src-body { min-height: 80px; }
.wiki-reader__src-meta {
  margin: 0 0 8px; font-size: 12px; color: var(--kb-text-tertiary);
  overflow-wrap: anywhere;
}
.wiki-reader__src-text {
  margin: 0; font-size: 13.5px; line-height: 1.7; overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.wiki-reader__src-hint { margin: 8px 0 0; font-size: 12px; color: var(--kb-text-tertiary); }
.wiki-reader__src-error { margin: 0; font-size: 13px; color: var(--el-color-danger, #f56c6c); }

.wiki-reader__shell.is-two-col { grid-template-columns: 236px minmax(0, 1fr); }
@media (max-width: 1280px) {
  .wiki-reader__shell { grid-template-columns: 212px minmax(0, 1fr) 252px; }
}
@media (max-width: 1100px) {
  .wiki-reader__shell { grid-template-columns: 200px minmax(0, 1fr); }
  .wiki-reader__ctx {
    grid-column: 1 / -1; border-left: 0; border-top: 1px solid var(--kb-border-light, #f1f5f9);
    display: grid; grid-template-columns: 1fr 1fr;
  }
  .wiki-reader__ctx-block + .wiki-reader__ctx-block { border-top: 0; border-left: 1px solid var(--kb-border-light, #f1f5f9); }
}
@media (max-width: 720px) {
  .wiki-reader__shell { display: flex; flex-direction: column; }
  .wiki-reader__toc { border-right: 0; border-bottom: 1px solid var(--kb-border-light, #f1f5f9); }
  .wiki-reader__ctx { display: flex; flex-direction: column; }
  .wiki-reader__ctx-block + .wiki-reader__ctx-block { border-left: 0; border-top: 1px solid var(--kb-border-light, #f1f5f9); }
}
</style>
