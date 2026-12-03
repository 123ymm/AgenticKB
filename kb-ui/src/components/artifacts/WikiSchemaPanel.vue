<template>
  <section class="wiki-schema" data-test="wiki-schema-panel" v-loading="loading">
    <div class="wiki-schema__header">
      <h2>{{ revision === undefined ? t('artifacts.wiki.schema.title') : t('artifacts.wiki.schema.revisionTitle', { r: revision }) }}</h2>
      <div class="wiki-schema__actions">
        <el-tag v-if="revision === undefined && view && !view.editable" type="warning" effect="plain" size="small">
          {{ t('artifacts.wiki.schema.locked') }}
        </el-tag>
        <el-button v-if="error" size="small" @click="load">{{ t('artifacts.wiki.schema.refresh') }}</el-button>
        <el-button v-if="revision === undefined" type="primary" size="small" :disabled="!view?.editable || busy" data-test="wiki-type-add" @click="edit()">
          {{ t('artifacts.wiki.schema.add') }}
        </el-button>
      </div>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-alert v-if="impact" :title="impact" type="warning" show-icon @close="impact = ''" />
    <el-table v-if="view" :data="view.schema.page_types" size="small" row-key="key">
      <el-table-column :label="t('artifacts.wiki.pageType')" min-width="190">
        <template #default="{ row }">
          <strong>{{ row.name }}</strong>
          <el-tag v-if="BUILTIN.has(row.key)" size="small" effect="plain" class="wiki-schema__tag">{{ t('artifacts.wiki.schema.builtin') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="key" :label="t('artifacts.wiki.keyLabel')" min-width="100" />
      <el-table-column prop="description" :label="t('artifacts.wiki.schema.purpose')" min-width="150" show-overflow-tooltip />
      <el-table-column :label="t('common.actions')" width="145">
        <template #default="{ row }">
          <el-button link type="primary" :disabled="busy" @click="edit(row)">
            {{ !view.editable ? t('common.view') : t('artifacts.wiki.schema.edit') }}
          </el-button>
          <el-button v-if="revision === undefined && !BUILTIN.has(row.key)" link type="danger" :disabled="!view.editable || busy" @click="remove(row)">
            {{ t('common.delete') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialog" class="wiki-schema__type-dialog" top="6vh" width="min(900px, 94vw)"
      :title="readOnly ? t('artifacts.wiki.schema.viewTitle') : editingKey ? t('artifacts.wiki.schema.editTitle') : t('artifacts.wiki.schema.add')" append-to-body>
      <el-form class="wiki-schema__type-form" label-position="top" size="small" @submit.prevent="saveType">
        <el-form-item :label="t('artifacts.wiki.schema.nameLabel')" required>
          <el-input v-model="form.name" :placeholder="t('artifacts.wiki.schema.namePlaceholder')" maxlength="120"
            :disabled="readOnly || busy || BUILTIN.has(editingKey)" data-test="wiki-type-name" />
        </el-form-item>
        <el-form-item :label="t('artifacts.wiki.schema.keyFormLabel')" required>
          <el-input v-model="form.key" :placeholder="t('artifacts.wiki.schema.keyPlaceholder')" maxlength="64"
            :disabled="readOnly || !!editingKey || busy" data-test="wiki-type-key" />
        </el-form-item>
        <el-form-item :label="t('artifacts.wiki.schema.purpose')">
          <el-input v-model="form.description" type="textarea" :placeholder="t('artifacts.wiki.schema.purposePlaceholder')"
            :autosize="{ minRows: 1, maxRows: 4 }"
            maxlength="4000" :disabled="readOnly || busy" />
        </el-form-item>
        <el-form-item :label="t('artifacts.wiki.schema.pageInstruction')">
          <el-input v-model="structure.generation_instruction" type="textarea" :placeholder="t('artifacts.wiki.schema.pageInstructionPlaceholder')"
            :autosize="{ minRows: 1, maxRows: 4 }"
            maxlength="4000" :disabled="readOnly || busy || !view?.editable" />
        </el-form-item>
        <el-alert v-if="formError" class="wiki-schema__form-error" :title="formError" type="error" :closable="false" />
      </el-form>
      <WikiSchemaStructureEditor v-if="dialog" v-model="structure" :disabled="readOnly || busy || !view?.editable"
        :locks="baseline?.system_locks?.[editingKey]" />
      <template #footer>
        <el-button :disabled="busy" @click="dialog = false">{{ readOnly ? t('artifacts.wiki.close') : t('common.cancel') }}</el-button>
        <el-button v-if="!readOnly" type="primary" :loading="busy" data-test="wiki-type-save" @click="saveType">{{ t('artifacts.wiki.schema.save') }}</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { ref, shallowRef, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { t } from '@/locales/t'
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
      ? t('artifacts.wiki.schema.impactMissing', { titles: missing.map(page => page.title).join('、') })
      : affected.length ? t('artifacts.wiki.schema.impactAffected', { n: affected.length }) : ''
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
    formError.value = t('artifacts.wiki.schema.errorNameKey')
    return
  }
  const previous = source.schema.page_types.find(definition => definition.key === key)
  if (previous && !editingKey.value) {
    formError.value = t('artifacts.wiki.schema.errorKeyExists')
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
    await ElMessageBox.confirm(t('artifacts.wiki.schema.confirmDelete', { name: row.name }), t('artifacts.wiki.schema.confirmDeleteTitle'), { type: 'warning' })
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
