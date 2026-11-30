<template>
  <div class="wiki-candidate" data-test="wiki-candidate-editor">
    <div class="wiki-candidate__head">
      <strong>目录草案</strong>
      <span>{{ leaves.length }} 页 / {{ limit }} 页</span>
      <span>{{ clusters.length }} 个可选素材簇</span>
      <span v-if="dirty" role="status">有未保存的调整</span>
    </div>
    <p>为待写页面选择页型和素材簇。重名时可关联已有页面，或明确选择新建。拖动节点可换序或移入分组。</p>
    <!-- @vue-generic {WikiCandidateLeaf} -->
    <WikiDirectoryTree :nodes="nodes" :editable="editable" @change="markDirty">
      <template #group-actions="{ group }">
        <button type="button" class="wiki-candidate__text" @click="addPage(group.children)">＋ 待写页</button>
      </template>
      <template #page="{ page }">
        <div class="wiki-candidate__page">
          <el-input v-model="page.title" size="small" maxlength="200" placeholder="页面标题"
            aria-label="页面标题" :disabled="!editable" @update:model-value="markDirty" />
          <el-select v-model="page.page_type" size="small" aria-label="页型" :disabled="!editable"
            @change="markDirty">
            <el-option v-for="key in pageTypes" :key="key" :label="typeLabels[key] || key" :value="key" />
          </el-select>
          <el-select v-model="page.cluster_ids" size="small" multiple filterable collapse-tags collapse-tags-tooltip
            aria-label="素材簇" placeholder="选择素材簇" :disabled="!editable" @change="markDirty">
            <el-option v-for="cluster in clusters" :key="cluster.cluster_id" :value="cluster.cluster_id"
              :label="`${cluster.label || cluster.cluster_id}（${cluster.members} 条）`" />
          </el-select>
          <el-select :model-value="page.page_key ?? (page.create_new ? true : '')" size="small" filterable
            aria-label="写入目标" :disabled="!editable" @change="setTarget(page, $event)">
            <el-option label="未指定" value="" />
            <el-option label="新建页面" :value="true" />
            <el-option v-for="target in targetOptions(page)" :key="target.page_key" :value="target.page_key"
              :label="`关联：${target.title}（${typeLabels[target.page_type] || target.page_type}）${target.hint}`" />
          </el-select>
          <button v-if="editable" type="button" class="wiki-candidate__text" aria-label="移除待写页"
            title="移除待写页" @click="removePage(page.node_id)">✕</button>
        </div>
      </template>
    </WikiDirectoryTree>
    <div v-if="canWrite" class="wiki-candidate__foot">
      <el-button size="small" :disabled="busy" @click="addGroup">＋ 新增分组</el-button>
      <el-button size="small" :disabled="busy || !pageTypes.length" @click="addPage(nodes)">＋ 新增待写页</el-button>
      <el-button size="small" data-test="wiki-candidate-save" :disabled="busy || !dirty || tooMany"
        @click="emit('save', payload())">保存目录草案</el-button>
      <el-button size="small" type="primary" data-test="wiki-toc-confirm" :disabled="busy || !canConfirm"
        @click="emit('confirm', payload())">确认目录，开始写作</el-button>
      <el-button size="small" text type="danger" :disabled="busy" data-test="wiki-toc-cancel"
        @click="emit('cancel')">取消编译</el-button>
    </div>
    <p v-if="tooMany" role="alert">待写页超过 {{ limit }} 页，请移除部分页面。</p>
    <p v-else-if="incomplete" role="status">还有 {{ incomplete }} 页需要填写标题或选择素材簇。</p>
    <p v-else-if="!leaves.length">确认前至少添加一篇待写页。</p>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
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
const editable = computed(() => props.canWrite && !props.busy)
const leaves = computed(() => tocLeaves<WikiCandidateLeaf>(nodes.value))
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
}, { immediate: true })

function markDirty(): void { dirty.value = true }

function setTarget(page: WikiCandidateLeaf, value: unknown): void {
  page.page_key = typeof value === 'string' && value ? value : undefined
  page.create_new = value === true ? true : undefined
  markDirty()
}

function payload(): WikiTocTree<WikiCandidateLeaf> {
  return { format_version: 2, nodes: nodes.value }
}

defineExpose({ payload, dirty })

function addGroup(): void {
  nodes.value.push(newTocGroup<WikiCandidateLeaf>('新分组'))
  markDirty()
}

function addPage(children: WikiTreeNode<WikiCandidateLeaf>[]): void {
  if (!props.pageTypes.length) return
  children.push({ type: 'page', node_id: newTocId(), title: '', page_type: props.pageTypes[0], cluster_ids: [] })
  markDirty()
}

function removePage(id: string, items = nodes.value): boolean {
  for (const [index, item] of items.entries()) {
    if (item.node_id === id) {
      items.splice(index, 1)
      markDirty()
      return true
    }
    if (item.type === 'group' && removePage(id, item.children)) return true
  }
  return false
}
</script>

<style scoped>
.wiki-candidate { display: grid; gap: 10px; }
.wiki-candidate p { margin: 0; color: var(--kb-text-secondary, #475569); font-size: 12px; }
.wiki-candidate__head, .wiki-candidate__foot { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.wiki-candidate__head span { color: var(--kb-text-secondary, #475569); font-size: 12px; }
.wiki-candidate__foot :deep(.el-button) { margin: 0; }
.wiki-candidate__page { display: grid; grid-template-columns: minmax(130px, 2fr) minmax(90px, 1fr) minmax(140px, 2fr) minmax(126px, 1.5fr) auto; width: 100%; gap: 6px; align-items: center; }
.wiki-candidate__text { border: 0; background: transparent; padding: 2px; color: var(--kb-accent, #0891b2); cursor: pointer; white-space: nowrap; }
@media (max-width: 760px) { .wiki-candidate__page { grid-template-columns: minmax(100px, 1fr); } }
</style>
