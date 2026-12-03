<template>
  <el-tabs v-model="tab" class="wiki-shape__tabs">
    <el-tab-pane label="正文块" name="blocks">
      <div class="wiki-shape__body">
        <div>
          <div class="wiki-shape__actions">
            <el-button size="small" :disabled="disabled" data-test="wiki-add-root-block" @click="addBlock()">新增顶层块</el-button>
          </div>
          <div class="wiki-shape__tree">
            <button v-for="node in nodes" :key="node.block.key" type="button" :aria-pressed="node.block === selection"
              :style="{ paddingLeft: (8 + Math.min(node.depth, 9) * 14) + 'px' }" @click="selection = node.block">
              {{ node.block.name }}
              <small>{{ blockLocked(node.block) ? '内置' : node.block.required ? '必填' : '' }}</small>
            </button>
            <p v-if="!nodes.length">暂无正文块</p>
          </div>
        </div>
        <div v-if="selected" class="wiki-shape__fields">
          <label class="wiki-shape__field">
            <span>块名称</span>
            <el-input v-model="selected.block.name" placeholder="例如，处理步骤" :disabled="blockLocked(selected.block)" maxlength="120" />
          </label>
          <div class="wiki-shape__actions">
            <code>{{ selected.block.key }}</code>
            <el-tag v-if="selected.block.kind === 'blockquote'" size="small" effect="plain">引用格式</el-tag>
            <el-checkbox v-model="selected.block.required" :disabled="blockLocked(selected.block) || !!locks">必填</el-checkbox>
          </div>
          <label class="wiki-shape__field">
            <span>本块写作说明</span>
            <el-input v-model="selected.block.instruction" type="textarea" placeholder="例如，按照操作顺序列出处理步骤"
              maxlength="4000" :disabled="blockLocked(selected.block)" />
          </label>
          <label class="wiki-shape__field">
            <span>格式示例</span>
            <el-input v-model="selected.block.example" type="textarea" placeholder="例如，1. 检查电源状态&#10;2. 确认告警信息"
              maxlength="4000" :disabled="blockLocked(selected.block)" />
          </label>
          <el-checkbox :model-value="selected.block.rules?.citation_policy === 'per_item'"
            :disabled="blockLocked(selected.block)" @change="(value: boolean) => changeRule({ citation_policy: value ? 'per_item' : null })">
            提示每个条目附来源引用
          </el-checkbox>
          <el-checkbox :model-value="!!selected.block.rules?.wiki_links" :disabled="blockLocked(selected.block)"
            @change="(value: boolean) => changeRule({ wiki_links: value ? 'inline' : null })">
            生成时加入站内链接
          </el-checkbox>
          <template v-if="selected.block.rules?.wiki_links">
            <label class="wiki-shape__field">
              <span>链接样式</span>
              <el-select :model-value="selected.block.rules.wiki_links" :disabled="blockLocked(selected.block)"
                @update:model-value="(value: 'inline' | 'list' | 'explained') => changeRule({ wiki_links: value })">
                <el-option label="正文中的关键词" value="inline" />
                <el-option label="页面列表" value="list" />
                <el-option label="页面列表加关系说明" value="explained" />
              </el-select>
            </label>
            <label class="wiki-shape__field">
              <span>链接要求</span>
              <el-input :model-value="selected.block.rules.link_instruction" :disabled="blockLocked(selected.block)" maxlength="4000"
                placeholder="例如，优先链接到相关操作指南" @update:model-value="(value: string) => changeRule({ link_instruction: value })" />
            </label>
          </template>
          <div class="wiki-shape__actions">
            <el-button size="small" :disabled="disabled || selected.block.kind === 'blockquote'" @click="addBlock(selected.block)">新增子块</el-button>
            <el-button size="small" :disabled="blockLocked(selected.block) || selected.index === 0" @click="move(-1)">上移</el-button>
            <el-button size="small" :disabled="blockLocked(selected.block) || selected.index === selected.siblings.length - 1" @click="move(1)">下移</el-button>
            <el-button size="small" type="danger" plain :disabled="blockLocked(selected.block)" @click="removeBlock">删除块</el-button>
          </div>
        </div>
      </div>
    </el-tab-pane>
    <el-tab-pane label="页面属性" name="metadata">
      <el-button size="small" :disabled="disabled" data-test="wiki-add-meta-field" @click="addField">新增属性</el-button>
      <section v-for="(item, index) in model.metadata_fields" :key="index" class="wiki-shape__attribute">
        <div class="wiki-shape__attribute-row">
          <label class="wiki-shape__field"><span>名称</span>
            <el-input v-model="item.name" placeholder="例如，优先级" maxlength="120" :disabled="fieldLocked(item)" />
          </label>
          <label class="wiki-shape__field"><span>标识</span>
            <el-input v-model="item.key" placeholder="例如，priority" maxlength="64" :disabled="fieldLocked(item) || !newFields.has(item)" />
          </label>
          <label class="wiki-shape__field"><span>类型</span>
            <el-select v-model="item.type" :disabled="fieldLocked(item)" @change="resetOptions(item)">
              <el-option label="文本" value="text" />
              <el-option label="数字" value="number" />
              <el-option label="布尔" value="boolean" />
              <el-option label="枚举" value="enum" />
            </el-select>
          </label>
          <el-checkbox v-model="item.required" :disabled="fieldLocked(item)">必填</el-checkbox>
          <el-button size="small" plain type="danger" :disabled="fieldLocked(item)" @click="model.metadata_fields?.splice(index, 1)">删除字段</el-button>
        </div>
        <label v-if="item.type === 'enum'" class="wiki-shape__field"><span>枚举选项，每行一项</span>
          <el-input type="textarea" placeholder="例如：&#10;高&#10;中&#10;低"
            :model-value="enumInput.get(item) ?? item.options?.join('\n')" :disabled="fieldLocked(item)"
            @update:model-value="(value: string) => changeOptions(item, value)" />
        </label>
        <div class="wiki-shape__attribute-row">
          <label class="wiki-shape__field"><span>字段说明</span>
            <el-input v-model="item.description" placeholder="例如，标识问题的处理优先级" maxlength="4000" :disabled="fieldLocked(item)" />
          </label>
          <label class="wiki-shape__field"><span>自动填写说明</span>
            <el-input v-model="item.instruction" placeholder="例如，根据问题影响程度填写高、中或低" maxlength="4000" :disabled="fieldLocked(item)" />
          </label>
        </div>
      </section>
    </el-tab-pane>
  </el-tabs>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import type { WikiBlockDefinition, WikiMetadataFieldDefinition, WikiPageTypeDefinition } from '@/types/artifacts'

const model = defineModel<WikiPageTypeDefinition>({ required: true })
const props = defineProps<{
  disabled: boolean
  locks?: { block_keys: string[]; field_keys: string[] }
}>()
const tab = ref('blocks')
const selection = ref<WikiBlockDefinition>()
const newFields = new WeakSet<WikiMetadataFieldDefinition>()
const enumInput = new WeakMap<WikiMetadataFieldDefinition, string>()
const blockLocked = (block: WikiBlockDefinition) => props.disabled || !!props.locks?.block_keys.includes(block.key)
const fieldLocked = (field: WikiMetadataFieldDefinition) => props.disabled || !!props.locks?.field_keys.includes(field.key)

interface Node {
  block: WikiBlockDefinition
  siblings: WikiBlockDefinition[]
  index: number
  depth: number
}
function flatten(siblings: WikiBlockDefinition[], depth = 0): Node[] {
  return siblings.flatMap((block, index) => [
    { block, index, siblings, depth }, ...flatten(block.children ?? [], depth + 1),
  ])
}
const nodes = computed(() => flatten(model.value.blocks ?? []))
const selected = computed(() => nodes.value.find(node => node.block === selection.value) ?? nodes.value[0])
watch(model, () => { selection.value = undefined })

function newKey(prefix: string, occupied: string[]) {
  let next = occupied.length + 1
  while (occupied.includes(prefix + next)) next += 1
  return prefix + next
}

function addBlock(parent?: WikiBlockDefinition) {
  const siblings = parent ? (parent.children ??= []) : (model.value.blocks ??= [])
  const key = newKey('block-', nodes.value.map(node => node.block.key))
  siblings.push({ key, name: '新正文块', kind: 'section', required: false, children: [] })
  selection.value = siblings[siblings.length - 1]
}

function move(direction: number) {
  const node = selected.value
  if (!node || blockLocked(node.block)) return
  const destination = node.index + direction
  if (destination < 0 || destination >= node.siblings.length) return
  node.siblings.splice(node.index, 1)
  node.siblings.splice(destination, 0, node.block)
  selection.value = node.block
}

async function removeBlock() {
  const item = selected.value
  if (!item || blockLocked(item.block)) return
  try {
    await ElMessageBox.confirm('保存后，已使用该块的页面会保留原文并提示检查正文。', '删除正文块', { type: 'warning' })
  } catch {
    return
  }
  const index = item.siblings.indexOf(item.block)
  if (index >= 0) item.siblings.splice(index, 1)
  selection.value = undefined
}

function changeRule(rule: NonNullable<WikiBlockDefinition['rules']>) {
  const node = selected.value
  if (node) node.block.rules = { ...node.block.rules, ...rule }
}

function addField() {
  const fields = (model.value.metadata_fields ??= [])
  fields.push({ key: newKey('field-', fields.map(item => item.key)), name: '', type: 'text' })
  newFields.add(fields[fields.length - 1])
}

function changeOptions(item: WikiMetadataFieldDefinition, value: string) {
  enumInput.set(item, value)
  item.options = value.split('\n').map(option => option.trim()).filter(Boolean)
}

function resetOptions(item: WikiMetadataFieldDefinition) {
  enumInput.delete(item)
  item.options = []
}
</script>

<style scoped>
.wiki-shape__tabs { --el-tabs-header-height: 34px; }
.wiki-shape__tabs :deep(.el-tabs__header) { margin-bottom: 8px; }
.wiki-shape__body, .wiki-shape__attribute-row { display: grid; gap: 10px; }
.wiki-shape__body { grid-template-columns: minmax(145px, 29%) minmax(0, 1fr); }
.wiki-shape__attribute-row { grid-template-columns: repeat(auto-fit, minmax(125px, 1fr)); align-items: end; }
.wiki-shape__fields, .wiki-shape__field, .wiki-shape__attribute { display: grid; gap: 6px; min-width: 0; }
.wiki-shape__field { font-size: 13px; }
.wiki-shape__actions { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.wiki-shape__actions :deep(.el-button + .el-button) { margin-left: 0; }
.wiki-shape__tree { display: grid; margin-top: 6px; max-height: 320px; overflow: auto; }
.wiki-shape__tree button { border: 0; padding: 7px; text-align: left; background: transparent; color: var(--el-text-color-primary); cursor: pointer; }
.wiki-shape__tree button[aria-pressed=true] { background: var(--el-color-primary-light-9); }
.wiki-shape__tree small { color: var(--el-text-color-secondary); }
.wiki-shape__attribute { margin-top: 8px; padding: 8px; border: 1px solid var(--el-border-color-light); border-radius: 6px; }
@media (max-width: 620px) { .wiki-shape__body { grid-template-columns: 1fr; } }
</style>
