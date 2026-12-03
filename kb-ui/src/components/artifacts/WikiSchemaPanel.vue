<template>
  <section class="wiki-schema" data-test="wiki-schema-panel" v-loading="loading">
    <div class="wiki-schema__header">
      <h2>{{ revision === undefined ? '定义页型' : `r${revision} 页型定义` }}</h2>
      <div class="wiki-schema__actions">
        <el-tag v-if="revision === undefined && view && !view.editable" type="warning" effect="plain" size="small">
          本轮页型定义已锁定
        </el-tag>
        <el-button v-if="error" size="small" @click="load">刷新</el-button>
        <el-button v-if="revision === undefined" type="primary" size="small" :disabled="!view?.editable || busy" data-test="wiki-type-add" @click="edit()">
          新增页型
        </el-button>
      </div>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-alert v-if="impact" :title="impact" type="warning" show-icon @close="impact = ''" />
    <el-table v-if="view" :data="view.schema.page_types" size="small" row-key="key">
      <el-table-column label="页型" min-width="190">
        <template #default="{ row }">
          <strong>{{ row.name }}</strong>
          <el-tag v-if="BUILTIN.has(row.key)" size="small" effect="plain" class="wiki-schema__tag">系统内置</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="key" label="标识" min-width="100" />
      <el-table-column prop="description" label="用途" min-width="150" show-overflow-tooltip />
      <el-table-column label="操作" width="145">
        <template #default="{ row }">
          <el-button link type="primary" :disabled="busy" @click="edit(row)">
            {{ !view.editable ? '查看' : '编辑' }}
          </el-button>
          <el-button v-if="revision === undefined && !BUILTIN.has(row.key)" link type="danger" :disabled="!view.editable || busy" @click="remove(row)">
            删除
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialog" class="wiki-schema__type-dialog" top="6vh" width="min(900px, 94vw)"
      :title="readOnly ? '查看页型' : editingKey ? '编辑页型' : '新增页型'" append-to-body>
      <el-form class="wiki-schema__type-form" label-position="top" size="small" @submit.prevent="saveType">
        <el-form-item label="页型名称" required>
          <el-input v-model="form.name" placeholder="例如，常见问题" maxlength="120"
            :disabled="readOnly || busy || BUILTIN.has(editingKey)" data-test="wiki-type-name" />
        </el-form-item>
        <el-form-item label="页型标识" required>
          <el-input v-model="form.key" placeholder="例如 faq，使用小写英文字母、数字、下划线或连字符" maxlength="64"
            :disabled="readOnly || !!editingKey || busy" data-test="wiki-type-key" />
        </el-form-item>
        <el-form-item label="用途">
          <el-input v-model="form.description" type="textarea" placeholder="例如，回答设备使用中的常见问题"
            :autosize="{ minRows: 1, maxRows: 4 }"
            maxlength="4000" :disabled="readOnly || busy" />
        </el-form-item>
        <el-form-item label="整页写作说明">
          <el-input v-model="structure.generation_instruction" type="textarea" placeholder="例如，根据给定材料回答问题，语言简洁，分步骤说明"
            :autosize="{ minRows: 1, maxRows: 4 }"
            maxlength="4000" :disabled="readOnly || busy || !view?.editable" />
        </el-form-item>
        <el-alert v-if="formError" class="wiki-schema__form-error" :title="formError" type="error" :closable="false" />
      </el-form>
      <WikiSchemaStructureEditor v-if="dialog" v-model="structure" :disabled="readOnly || busy || !view?.editable"
        :locks="baseline?.system_locks?.[editingKey]" />
      <template #footer>
        <el-button :disabled="busy" @click="dialog = false">{{ readOnly ? '关闭' : '取消' }}</el-button>
        <el-button v-if="!readOnly" type="primary" :loading="busy" data-test="wiki-type-save" @click="saveType">保存页型</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { ref, shallowRef, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { useArtifactsApi } from '@/api/artifacts'
import { apiErrorDetail } from '@/api/proxyClient'
import WikiSchemaStructureEditor from './WikiSchemaStructureEditor.vue'
import type { WikiPageTypeDefinition, WikiSchemaEnvelope } from '@/types/artifacts'

const props = defineProps<{ artifactId: string; artifactUpdatedAt?: string; compileState?: string; revision?: number }>()
const emit = defineEmits<{ changed: [] }>()
const api = useArtifactsApi()
const BUILTIN = new Set(['topic', 'glossary', 'open_question', 'contradiction'])

const view = shallowRef<WikiSchemaEnvelope | null>(null)
const baseline = shallowRef<WikiSchemaEnvelope | null>(null)
const loading = ref(false)
const busy = ref(false)
const dialog = ref(false)
const readOnly = ref(false)
const editingKey = ref('')
const form = ref({ key: '', name: '', description: '' })
const structure = ref<WikiPageTypeDefinition>({ key: '', name: '', blocks: [], metadata_fields: [] })
const formError = ref('')
const error = ref('')
const impact = ref('')
let request = 0

async function load() {
  const current = ++request
  loading.value = true
  error.value = ''
  try {
    const response = await api.getWikiSchema(props.artifactId,
      props.revision === undefined ? { draft: true } : { revision: props.revision })
    if (current === request) view.value = response
  } catch (cause) {
    const message = await apiErrorDetail(cause)
    if (current === request) {
      view.value = null
      error.value = message
    }
  } finally {
    if (current === request) loading.value = false
  }
}

watch(() => props.artifactId, () => {
  view.value = null
  baseline.value = null
  impact.value = ''
  dialog.value = false
})
watch(() => [props.artifactId, props.artifactUpdatedAt, props.compileState, props.revision], load, { immediate: true })

function edit(row?: WikiPageTypeDefinition) {
  baseline.value = view.value
  editingKey.value = row?.key ?? ''
  readOnly.value = !view.value?.editable
  form.value = { key: row?.key ?? '', name: row?.name ?? '', description: row?.description ?? '' }
  structure.value = row ? JSON.parse(JSON.stringify(row)) : { key: '', name: '', blocks: [], metadata_fields: [] }
  formError.value = ''
  dialog.value = true
}

async function replace(definitions: WikiPageTypeDefinition[], source: WikiSchemaEnvelope) {
  if (busy.value || !source.updated_at) return false
  const artifactId = props.artifactId
  busy.value = true
  try {
    const response = await api.saveWikiSchema(artifactId, { ...source.schema, page_types: definitions }, source.updated_at)
    if (artifactId !== props.artifactId) return false
    view.value = response
    const affected = response.affected_pages ?? []
    const missing = affected.filter(page => page.missing_page_type)
    impact.value = missing.length
      ? `以下草稿页面需要重新选择页型：${missing.map(page => page.title).join('、')}`
      : affected.length ? `${affected.length} 篇草稿页面使用了本次修改的定义。` : ''
    emit('changed')
    return true
  } catch (cause) {
    const message = await apiErrorDetail(cause)
    if (artifactId === props.artifactId) {
      if (dialog.value) formError.value = message
      else error.value = message
    }
    return false
  } finally {
    busy.value = false
  }
}

async function saveType() {
  const source = baseline.value
  if (!source || readOnly.value || busy.value) return
  const name = form.value.name.trim(), key = form.value.key.trim()
  if (!name || !/^[a-z][a-z0-9_-]{0,63}$/.test(key)) {
    formError.value = '请填写名称和合法标识。标识须以小写字母开头。'
    return
  }
  const previous = source.schema.page_types.find(definition => definition.key === key)
  if (previous && !editingKey.value) {
    formError.value = '该页型标识已存在。'
    return
  }
  const definition = { ...structure.value, key, name, description: form.value.description.trim() }
  const definitions = previous
    ? source.schema.page_types.map(item => item.key === key ? definition : item)
    : [...source.schema.page_types, definition]
  if (await replace(definitions, source)) dialog.value = false
}

async function remove(row: WikiPageTypeDefinition) {
  const source = view.value
  const artifactId = props.artifactId
  if (!source?.editable || BUILTIN.has(row.key)) return
  try {
    await ElMessageBox.confirm(`删除「${row.name}」后，使用它的草稿页面需要重新选择页型。`, '删除页型', { type: 'warning' })
  } catch {
    return
  }
  if (artifactId === props.artifactId) {
    await replace(source.schema.page_types.filter(definition => definition.key !== row.key), source)
  }
}
</script>

<style scoped>
.wiki-schema { display: grid; gap: 12px; padding: 14px; border: 1px solid var(--el-border-color-light); border-radius: 8px; background: var(--el-bg-color); }
.wiki-schema__header, .wiki-schema__actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.wiki-schema__header { justify-content: space-between; }
.wiki-schema__header h2 { margin: 0; font-size: 15px; }
.wiki-schema__tag { margin-left: 8px; }
:global(.wiki-schema__type-dialog) { display: flex; flex-direction: column; max-height: 88vh; }
:global(.wiki-schema__type-dialog > .el-dialog__body) { min-height: 0; overflow-y: auto; }
.wiki-schema__type-form {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 14px; margin-bottom: 8px;
}
.wiki-schema__type-form :deep(.el-form-item) { min-width: 0; margin-bottom: 0; }
.wiki-schema__type-form :deep(.el-form-item__label) { margin-bottom: 4px; line-height: 1.45; }
.wiki-schema__form-error { grid-column: 1 / -1; }
@media (max-width: 600px) { .wiki-schema__type-form { grid-template-columns: 1fr; } }
</style>
