<template>
  <div class="directory-tree">
    <section v-for="(item, index) in nodes" :key="item.node_id"
      :data-test="item.type === 'group' ? 'wiki-reader-toc-section' : undefined">
      <div class="directory-tree__row" :class="dropId === item.node_id ? `drop-${dropPosition}` : ''"
        :data-node-id="item.node_id"
        :draggable="editable" @dragstart.stop="startDrag($event, item.node_id)"
        @dragover.stop="dragOver($event, item)" @dragleave.stop="dropId = ''"
        @drop.stop="drop($event, item)" @dragend.stop="dropId = ''">
        <template v-if="item.type === 'group'">
          <button type="button" class="directory-tree__toggle" :aria-expanded="!folded.has(item.node_id)"
            :aria-label="folded.has(item.node_id) ? t('artifacts.wiki.tree.expand', { title: item.title }) : t('artifacts.wiki.tree.collapse', { title: item.title })"
            @click="toggle(item.node_id)">{{ folded.has(item.node_id) ? '▸' : '▾' }}</button>
          <input v-if="editable" v-model="item.title" :aria-label="t('artifacts.wiki.tree.groupTitle')" maxlength="200" @input="emit('change')">
          <strong v-else>{{ item.title }}</strong>
          <template v-if="editable && !hideNodeActions">
            <button type="button" class="directory-tree__action" @click="addChild(item)">{{ t('artifacts.wiki.tree.addSubgroup') }}</button>
            <slot name="group-actions" :group="item" />
            <button type="button" class="directory-tree__action"
              :aria-label="t('artifacts.wiki.tree.removeGroup')" :title="t('artifacts.wiki.tree.removeGroup')"
              @click="replace(index, item.children)">✕</button>
          </template>
        </template>
        <slot v-else name="page" :page="item" />
        <div v-if="editable && !hideNodeActions" class="directory-tree__moves">
          <button v-if="index > 0" type="button" class="directory-tree__action" :aria-label="t('artifacts.wiki.moveUp')" :title="t('artifacts.wiki.moveUp')"
            @click="move(item.node_id, nodes[index - 1].node_id, 'before')">↑</button>
          <button v-if="index + 1 < nodes.length" type="button" class="directory-tree__action" :aria-label="t('artifacts.wiki.moveDown')" :title="t('artifacts.wiki.moveDown')"
            @click="move(item.node_id, nodes[index + 1].node_id, 'after')">↓</button>
          <button v-if="nodes[index - 1]?.type === 'group'" type="button" class="directory-tree__action"
            :aria-label="t('artifacts.wiki.tree.moveToPrevGroup')" :title="t('artifacts.wiki.tree.moveToPrevGroup')"
            @click="move(item.node_id, nodes[index - 1].node_id, 'inside')">→</button>
          <button v-if="parent" type="button" class="directory-tree__action" :aria-label="t('artifacts.wiki.tree.moveOutGroup')" :title="t('artifacts.wiki.tree.moveOutGroup')"
            @click="move(item.node_id, parent, 'after')">←</button>
        </div>
      </div>
      <!-- @vue-generic {T} -->
      <WikiDirectoryTree v-if="item.type === 'group' && !folded.has(item.node_id)"
        class="directory-tree__children" :nodes="item.children" :root="root ?? nodes"
        :parent="item.node_id" :scope="dragType" :editable="editable" :hide-node-actions="hideNodeActions"
        @change="emit('change')">
        <template #page="scope"><slot name="page" v-bind="scope" /></template>
        <template #group-actions="scope"><slot name="group-actions" v-bind="scope" /></template>
      </WikiDirectoryTree>
    </section>
  </div>
</template>

<script setup lang="ts" generic="T extends { type: 'page'; node_id: string }">
import { ref } from 'vue'
import { t } from '@/locales/t'
import type { WikiTocGroup, WikiTreeNode } from '@/types/artifacts'
import { moveTocNode, newTocGroup, newTocId } from '@/utils/wikiToc'

defineOptions({ name: 'WikiDirectoryTree' })
const props = defineProps<{
  nodes: WikiTreeNode<T>[]
  root?: WikiTreeNode<T>[]
  parent?: string
  scope?: string
  editable?: boolean
  hideNodeActions?: boolean
}>()
const emit = defineEmits<{ change: [] }>()
defineSlots<{
  page(props: { page: T }): unknown
  'group-actions'(props: { group: WikiTocGroup<T> }): unknown
}>()
const folded = ref(new Set<string>())
const dropId = ref('')
type Position = 'before' | 'after' | 'inside'
const dropPosition = ref<Position>('before')
const dragType = props.scope ?? `application/x-agentickb-toc-${newTocId()}`

function toggle(id: string): void {
  if (!folded.value.delete(id)) folded.value.add(id)
}

function addChild(group: WikiTocGroup<T>): void {
  group.children.push(newTocGroup(t('artifacts.wiki.newGroup')))
  folded.value.delete(group.node_id)
  emit('change')
}

function replace(index: number, nodes: WikiTreeNode<T>[]): void {
  props.nodes.splice(index, 1, ...nodes)
  emit('change')
}

function move(id: string, target: string, where: Position): void {
  if (moveTocNode(props.root ?? props.nodes, id, target, where)) {
    if (where === 'inside') folded.value.delete(target)
    emit('change')
  }
}

function startDrag(event: DragEvent, id: string): void {
  if (!props.editable || !event.dataTransfer) return
  event.dataTransfer.setData(dragType, id)
  event.dataTransfer.effectAllowed = 'move'
}

function position(event: DragEvent, item: WikiTreeNode<T>): Position {
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const ratio = (event.clientY - box.top) / (box.height || 1)
  if (item.type === 'group' && ratio >= .25 && ratio <= .75) return 'inside'
  return ratio < .5 ? 'before' : 'after'
}

function dragOver(event: DragEvent, item: WikiTreeNode<T>): void {
  if (!props.editable || !event.dataTransfer?.types.includes(dragType)) return
  event.preventDefault()
  event.dataTransfer.dropEffect = 'move'
  dropId.value = item.node_id
  dropPosition.value = position(event, item)
}

function drop(event: DragEvent, item: WikiTreeNode<T>): void {
  const id = event.dataTransfer?.getData(dragType)
  if (!props.editable || !id) return
  event.preventDefault()
  dropId.value = ''
  move(id, item.node_id, position(event, item))
}
</script>

<style scoped>
.directory-tree__row { display: flex; align-items: center; gap: 4px; padding: 2px 0; min-height: 27px; }
.directory-tree__row[draggable='true'] { cursor: grab; }
.directory-tree__children { padding-inline-start: 12px; border-inline-start: 1px solid var(--kb-border-light, #e2e8f0); }
.directory-tree__row input { min-width: 0; flex: 1; font: inherit; padding: 3px 4px; border: 1px solid var(--kb-border-light, #e2e8f0); border-radius: 4px; }
.directory-tree__toggle, .directory-tree__action { background: transparent; border: 0; color: inherit; cursor: pointer; padding: 2px; white-space: nowrap; }
.directory-tree__moves { display: flex; gap: 1px; margin-inline-start: auto; font-size: 12px; }
.directory-tree__action:hover, .directory-tree__toggle:hover { color: var(--kb-accent, #0891b2); }
.drop-before { box-shadow: inset 0 2px var(--kb-accent, #0891b2); }
.drop-after { box-shadow: inset 0 -2px var(--kb-accent, #0891b2); }
.drop-inside { outline: 1px dashed var(--kb-accent, #0891b2); }
</style>
