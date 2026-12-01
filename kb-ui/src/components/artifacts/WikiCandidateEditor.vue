<template>
  <div class="wiki-candidate" data-test="wiki-candidate-editor">
    <header class="wiki-candidate__head">
      <div class="wiki-candidate__summary">
        <h3>目录草案</h3>
        <span>{{ leaves.length }} 页 / 上限 {{ limit }} 页</span>
        <span>{{ clusters.length }} 个可选素材簇</span>
        <span v-if="dirty" class="wiki-candidate__unsaved" role="status">有未保存的调整</span>
      </div>
      <p>拖动分组或页面可调整目录</p>
    </header>
    <div class="wiki-candidate__tree">
      <!-- @vue-generic {WikiCandidateLeaf} -->
      <WikiDirectoryTree :nodes="nodes" :editable="editable" hide-node-actions @change="markDirty">
        <template #page="{ page }">
          <div class="wiki-candidate__page">
            <el-input v-model="page.title" class="wiki-candidate__title" size="small" maxlength="200"
              placeholder="页面标题" aria-label="页面标题" :disabled="!editable" @update:model-value="markDirty">
              <template #prefix><el-icon><Document /></el-icon></template>
            </el-input>
            <el-select v-model="page.page_type" size="small" aria-label="页型" :disabled="!editable"
              @change="markDirty">
              <el-option v-for="key in pageTypes" :key="key" :label="typeLabels[key] || key" :value="key" />
            </el-select>
            <el-button class="wiki-candidate__pick-clusters" size="small" :disabled="busy"
              data-test="wiki-pick-clusters" aria-haspopup="dialog"
              :aria-label="`${clusterDialogTitle}：${page.title.trim() || '未命名页面'}`"
              @click="openClusterPicker(page)">{{ clusterDialogTitle }}</el-button>
            <el-select v-if="showTarget(page)" :model-value="page.page_key ?? (page.create_new ? true : '')"
              class="wiki-candidate__target" size="small" filterable placeholder="选择写入目标"
              aria-label="写入目标" :disabled="!editable" @change="setTarget(page, $event)">
              <el-option label="未指定" value="" />
              <el-option label="新建页面" :value="true" />
              <el-option v-for="target in targetOptions(page)" :key="target.page_key" :value="target.page_key"
                :label="`关联：${target.title}（${typeLabels[target.page_type] || target.page_type}）${target.hint}`" />
            </el-select>
          </div>
        </template>
      </WikiDirectoryTree>
      <p v-if="tooMany" class="wiki-candidate__notice" role="alert">待写页超过 {{ limit }} 页，请移除部分页面。</p>
      <p v-else-if="incomplete" class="wiki-candidate__notice" role="status">还有 {{ incomplete }} 页需要填写标题或选择素材簇。</p>
      <p v-else-if="!leaves.length" class="wiki-candidate__notice">确认前至少添加一篇待写页。</p>
    </div>
    <div v-if="canWrite" class="wiki-candidate__foot">
      <div class="wiki-candidate__actions">
        <el-button size="small" text :disabled="busy" @click="addGroup">＋ 新增分组</el-button>
        <el-button size="small" text :disabled="busy || !pageTypes.length || leaves.length >= limit"
          @click="addPage">＋ 新增待写页</el-button>
        <el-button size="small" data-test="wiki-candidate-save" :disabled="busy || !dirty || tooMany"
          @click="emit('save', payload())">保存目录草案</el-button>
      </div>
      <div class="wiki-candidate__actions wiki-candidate__actions--writing">
        <el-button size="small" text type="danger" :disabled="busy" data-test="wiki-toc-cancel"
          @click="emit('cancel')">取消编译</el-button>
        <slot name="writing-settings" />
        <el-button class="wiki-candidate__confirm" size="small" type="primary" data-test="wiki-toc-confirm"
          :disabled="busy || !canConfirm" @click="emit('confirm', payload())">确认目录，开始写作</el-button>
      </div>
    </div>
    <el-dialog v-if="clusterPage" :model-value="true" :title="clusterDialogTitle" width="min(640px, 94vw)"
      :close-on-click-modal="false" @close="clusterPage = null">
      <div class="wiki-candidate__cluster-picker">
        <p>{{ clusterPage.title.trim() || '未命名页面' }} · 已选 {{ selectedClusterIds.length }} 个簇</p>
        <el-input v-model="clusterSearch" clearable placeholder="搜索素材簇" aria-label="搜索素材簇" />
        <el-checkbox-group v-if="matchingClusters.length" v-model="selectedClusterIds"
          class="wiki-candidate__cluster-options" data-test="wiki-cluster-options" aria-label="可选素材簇" :disabled="!editable">
          <el-checkbox v-for="cluster in matchingClusters" :key="cluster.cluster_id" :value="cluster.cluster_id">
            <span>{{ cluster.label || cluster.cluster_id }}</span>
            <small class="wiki-candidate__cluster-count">{{ cluster.members }} 条切片</small>
          </el-checkbox>
        </el-checkbox-group>
        <p v-else>{{ clusters.length ? '未找到匹配的素材簇' : '本轮没有可选素材簇' }}</p>
      </div>
      <template #footer>
        <el-button @click="clusterPage = null">{{ canWrite ? '取消' : '关闭' }}</el-button>
        <el-button v-if="canWrite" type="primary" :disabled="!editable" data-test="wiki-apply-clusters"
          @click="applyClusterSelection">确认选择</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Document } from '@element-plus/icons-vue'
import type { WikiCandidateLeaf, WikiCandidateTarget, WikiTocCluster, WikiTocTree, WikiTreeNode } from '@/types/artifacts'
import { newTocGroup, newTocId, tocLeaves } from '@/utils/wikiToc'
import WikiDirectoryTree from './WikiDirectoryTree.vue'

const props = defineProps<{
  candidate: WikiTocTree<WikiCandidateLeaf>
  clusters: WikiTocCluster[]
  pageTypes: string[]
  typeLabels: Record<string, string>
  existingPages?: WikiCandidateTarget[]
  canWrite: boolean
  busy: boolean
}>()
const emit = defineEmits<{
  save: [toc: WikiTocTree<WikiCandidateLeaf>]
  confirm: [toc: WikiTocTree<WikiCandidateLeaf>]
  cancel: []
}>()
const limit = 200
const nodes = ref<WikiTreeNode<WikiCandidateLeaf>[]>([])
const dirty = ref(false)
const reportedConflicts = ref(new Map<string, string>())
const editable = computed(() => props.canWrite && !props.busy)
const clusterPage = ref<WikiCandidateLeaf | null>(null)
const clusterSearch = ref('')
const selectedClusterIds = ref<string[]>([])
const clusterDialogTitle = computed(() => props.canWrite ? '选择素材簇' : '查看素材簇')
const matchingClusters = computed(() => {
  const query = clusterSearch.value.trim().toLowerCase()
  return props.clusters.filter(cluster => `${cluster.label} ${cluster.cluster_id}`.toLowerCase().includes(query))
})
const leaves = computed(() => tocLeaves<WikiCandidateLeaf>(nodes.value))
const duplicateTitles = computed(() => {
  const seen = new Set((props.existingPages ?? []).map(page => page.title))
  const duplicates = new Set<string>()
  for (const page of leaves.value) {
    const title = page.title.trim()
    if (title && seen.has(title)) duplicates.add(title)
    seen.add(title)
  }
  return duplicates
})
const incomplete = computed(() => leaves.value.filter(page => !page.title.trim() || !page.cluster_ids.length).length)
const tooMany = computed(() => leaves.value.length > limit)
const canConfirm = computed(() => leaves.value.length > 0 && !tooMany.value && !incomplete.value)
const targets = computed(() => {
  const pages = props.existingPages ?? []
  const titleCounts = new Map<string, number>()
  const titleKey = (target: WikiCandidateTarget) => JSON.stringify([target.title, target.page_type])
  for (const page of pages) titleCounts.set(titleKey(page), (titleCounts.get(titleKey(page)) ?? 0) + 1)
  return pages.map(page => ({ ...page, hint: (titleCounts.get(titleKey(page)) ?? 0) > 1 ? ` · ${page.page_key}` : '' }))
})
const boundKeys = computed(() => new Set(leaves.value.map(page => page.page_key)))
const targetOptions = (page: WikiCandidateLeaf) => targets.value.filter(
  target => target.page_key === page.page_key || !boundKeys.value.has(target.page_key),
)

watch(() => props.candidate, candidate => {
  nodes.value = JSON.parse(JSON.stringify(candidate.nodes))
  dirty.value = false
  clusterPage.value = null
}, { immediate: true })

function markDirty(): void { dirty.value = true }

function openClusterPicker(page: WikiCandidateLeaf): void {
  clusterSearch.value = ''
  selectedClusterIds.value = [...page.cluster_ids]
  clusterPage.value = page
}

function applyClusterSelection(): void {
  const page = clusterPage.value
  if (!editable.value || !page) return
  const selected = selectedClusterIds.value
  if (selected.length !== page.cluster_ids.length || selected.some((id, index) => id !== page.cluster_ids[index])) {
    page.cluster_ids = [...selected]
    markDirty()
  }
  clusterPage.value = null
}

function setTarget(page: WikiCandidateLeaf, value: unknown): void {
  page.page_key = typeof value === 'string' && value ? value : undefined
  page.create_new = value === true ? true : undefined
  markDirty()
}

function showTarget(page: WikiCandidateLeaf): boolean {
  const title = page.title.trim()
  return Boolean(page.page_key || page.create_new || duplicateTitles.value.has(title) ||
    reportedConflicts.value.get(page.node_id) === title)
}

function revealTarget(nodeId: string): void {
  const page = leaves.value.find(page => page.node_id === nodeId)
  if (page) reportedConflicts.value.set(nodeId, page.title.trim())
}

function payload(): WikiTocTree<WikiCandidateLeaf> {
  return { format_version: 2, nodes: nodes.value }
}

defineExpose({ payload, dirty, revealTarget })

function addGroup(): void {
  nodes.value.push(newTocGroup<WikiCandidateLeaf>('新分组'))
  markDirty()
}

function addPage(): void {
  if (!props.pageTypes.length || leaves.value.length >= limit) return
  nodes.value.push({ type: 'page', node_id: newTocId(), title: '', page_type: props.pageTypes[0], cluster_ids: [] })
  markDirty()
}
</script>

<style scoped>
.wiki-candidate {
  container-type: inline-size; min-width: 0;
  border: 1px solid var(--kb-border, #e2e8f0); border-radius: 9px;
  background: var(--kb-bg-card, #fff);
}
.wiki-candidate p { margin: 0; color: var(--kb-text-secondary, #64748b); font-size: 12px; }
.wiki-candidate__head, .wiki-candidate__foot {
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 8px 16px; padding: 9px 12px;
}
.wiki-candidate__head {
  border-radius: 8px 8px 0 0; border-bottom: 1px solid var(--kb-border);
  background: var(--kb-bg-card-hover, #f8fafc);
}
.wiki-candidate__summary, .wiki-candidate__actions { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; }
.wiki-candidate__summary h3 { margin: 0; color: var(--kb-text-primary); font-size: 13px; font-weight: 600; }
.wiki-candidate__summary span { color: var(--kb-text-secondary); font-size: 12px; font-variant-numeric: tabular-nums; }
.wiki-candidate__summary .wiki-candidate__unsaved { color: var(--el-color-warning-dark-2, #9a6700); }
.wiki-candidate__tree { padding: 7px 12px 9px; }
.wiki-candidate__tree :deep(.directory-tree__row) { min-width: 0; border-radius: 6px; padding: 2px 4px; }
.wiki-candidate__tree :deep(.directory-tree__row:has(> .directory-tree__toggle)) {
  min-height: 33px; background: var(--kb-bg-card-hover, #f8fafc);
}
.wiki-candidate__tree :deep(.directory-tree__row > :is(input, strong)) {
  padding: 4px 6px; color: var(--kb-text-primary); font-size: 13px; font-weight: 600;
}
.wiki-candidate__tree :deep(.directory-tree__row > input) { border-color: transparent; background: transparent; }
.wiki-candidate__tree :deep(.directory-tree__row > input:hover) { border-color: var(--kb-border); }
.wiki-candidate__tree :deep(.directory-tree__row > input:focus) {
  outline: none; border-color: var(--kb-accent); background: var(--kb-bg-card);
}
.wiki-candidate__tree :deep(.directory-tree__toggle) {
  display: inline-grid; place-items: center; flex: 0 0 22px; height: 22px;
  color: var(--kb-text-secondary); font-size: 0; border-radius: 4px;
}
.wiki-candidate__tree :deep(.directory-tree__toggle::before) {
  content: ''; width: 5px; height: 5px; border: solid currentColor; border-width: 0 1.5px 1.5px 0;
  transform: translateX(-1px) rotate(-45deg);
}
.wiki-candidate__tree :deep(.directory-tree__toggle[aria-expanded='true']::before) { transform: translateY(-1px) rotate(45deg); }
.wiki-candidate__tree :deep(.directory-tree__toggle:hover) { background: var(--kb-accent-soft); color: var(--kb-accent); }
.wiki-candidate__tree :deep(.directory-tree__children) {
  margin: 4px 0 5px 14px; padding-inline-start: 9px; border-color: var(--kb-border, #e2e8f0);
}
.wiki-candidate__page {
  display: grid; grid-template-columns: minmax(0, 1fr) clamp(100px, 16%, 152px) max-content;
  width: 100%; gap: 8px; align-items: center; padding: 2px 4px;
  border-radius: 6px;
}
.wiki-candidate__page:hover, .wiki-candidate__page:focus-within { background: var(--kb-bg-card-hover, #f8fafc); }
.wiki-candidate__title :deep(.el-input__wrapper:not(.is-focus)) { box-shadow: none; background: transparent; }
.wiki-candidate__title:hover :deep(.el-input__wrapper:not(.is-focus)) { box-shadow: inset 0 0 0 1px var(--kb-border); }
.wiki-candidate__title :deep(.el-input__inner) { color: var(--kb-text-primary); font-weight: 500; }
.wiki-candidate__title :deep(.el-input__prefix) { color: var(--kb-text-secondary); }
.wiki-candidate__pick-clusters:not(.is-disabled) {
  --el-button-text-color: var(--kb-accent-dark, #0e7490);
  --el-button-bg-color: var(--kb-bg-card, #fff);
  --el-button-border-color: var(--kb-border, #e2e8f0);
  --el-button-hover-text-color: var(--kb-accent-dark, #0e7490);
  --el-button-hover-bg-color: var(--kb-accent-soft);
  --el-button-hover-border-color: var(--kb-accent-medium);
}
.wiki-candidate__target { grid-column: 1 / -1; width: min(360px, 100%); }
.wiki-candidate .wiki-candidate__notice { margin: 4px; padding: 4px 0; }
.wiki-candidate__foot {
  border-radius: 0 0 8px 8px; border-top: 1px solid var(--kb-border);
  background: var(--kb-bg-card-hover, #f8fafc);
}
.wiki-candidate__actions { gap: 6px; }
.wiki-candidate__actions--writing { margin-inline-start: auto; justify-content: flex-end; }
.wiki-candidate__actions :deep(.el-button) { margin: 0; min-height: 28px; }
.wiki-candidate__confirm:not(.is-disabled) {
  --el-button-bg-color: #0e7490;
  --el-button-border-color: #0e7490;
  --el-button-hover-bg-color: #155e75;
  --el-button-hover-border-color: #155e75;
  --el-button-active-bg-color: #164e63;
  --el-button-active-border-color: #164e63;
}
.wiki-candidate__cluster-picker { display: grid; gap: 12px; }
.wiki-candidate__cluster-options { display: grid; max-height: min(55vh, 360px); overflow-y: auto; border: 1px solid var(--el-border-color-light); border-radius: 6px; }
.wiki-candidate__cluster-options :deep(.el-checkbox) { margin: 0; height: auto; align-items: flex-start; padding: 8px 12px; white-space: normal; }
.wiki-candidate__cluster-options :deep(.el-checkbox + .el-checkbox) { border-top: 1px solid var(--el-border-color-light); }
.wiki-candidate__cluster-options :deep(.el-checkbox__label) { min-width: 0; overflow-wrap: anywhere; }
.wiki-candidate__cluster-count { display: block; color: var(--kb-text-secondary, #475569); }
@container (max-width: 450px) {
  .wiki-candidate__head, .wiki-candidate__foot { gap: 8px; }
  .wiki-candidate__page { grid-template-columns: minmax(0, 1fr) max-content; }
  .wiki-candidate__title { grid-column: 1 / -1; }
  .wiki-candidate__actions--writing { margin-inline-start: 0; justify-content: flex-start; }
}
</style>
