<template>
  <div class="wiki-candidate" data-test="wiki-candidate-editor">
    <div class="wiki-candidate__head">
      <strong>目录草案</strong>
      <span>{{ leaves.length }} 页 / {{ limit }} 页</span>
      <span>{{ clusters.length }} 个可选素材簇</span>
      <span v-if="dirty" role="status">有未保存的调整</span>
    </div>
    <p>为待写页面选择页型和素材簇。拖动节点可换序或移入分组。</p>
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
import type { WikiCandidateLeaf, WikiTocCluster, WikiTocTree, WikiTreeNode } from '@/types/artifacts'
import { newTocGroup, newTocId, tocLeaves } from '@/utils/wikiToc'
import WikiDirectoryTree from './WikiDirectoryTree.vue'

const props = defineProps<{
  candidate: WikiTocTree<WikiCandidateLeaf>
  clusters: WikiTocCluster[]
  pageTypes: string[]
  typeLabels: Record<string, string>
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

watch(() => props.candidate, candidate => {
  nodes.value = JSON.parse(JSON.stringify(candidate.nodes))
  dirty.value = false
}, { immediate: true })

function markDirty(): void { dirty.value = true }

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
.wiki-candidate__page { display: grid; grid-template-columns: minmax(130px, 2fr) minmax(90px, 1fr) minmax(140px, 2fr) auto; width: 100%; gap: 6px; align-items: center; }
.wiki-candidate__text { border: 0; background: transparent; padding: 2px; color: var(--kb-accent, #0891b2); cursor: pointer; white-space: nowrap; }
@media (max-width: 760px) { .wiki-candidate__page { grid-template-columns: minmax(100px, 1fr); } }
</style>
