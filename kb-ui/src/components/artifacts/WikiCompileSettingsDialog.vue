<template>
  <el-dialog :model-value="true" :title="title" width="min(680px, 94vw)" :close-on-click-modal="false"
    :close-on-press-escape="!busy" :show-close="!busy" @close="emit('close')">
    <form class="compile-settings" @submit.prevent="submit">
      <p v-if="mode === 'rewrite' && rewriteScope">
        {{ t('artifacts.wiki.compile.rewriteScope', { machine: rewriteScope.machine_pages, manual: rewriteScope.manual_pages }) }}
        <template v-if="rewriteScope.missing_pages"> {{ t('artifacts.wiki.compile.missingPages', { n: rewriteScope.missing_pages }) }}</template>
      </p>
      <fieldset v-for="group in visibleGroups" :key="group.name">
        <legend>{{ t(group.nameKey) }}</legend>
        <label v-for="field in group.fields" :key="field.key">
          <span>{{ t(field.label) }}</span>
          <el-input-number :model-value="getValue(field.key)"
            :min="settings.limits[field.key]?.[0]" :max="settings.limits[field.key]?.[1]"
            :step="field.step ?? 1" :precision="field.step ? undefined : 0"
            :disabled="busy || (field.key === 'toc_target_pages' && automatic)"
            :aria-label="t(field.label)" @update:model-value="(value: number | undefined) => setValue(field.key, value)" />
          <el-checkbox v-if="field.key === 'toc_target_pages'" :model-value="automatic" :disabled="busy"
            @change="setAutomatic($event === true)">{{ t('artifacts.wiki.compile.automatic') }}</el-checkbox>
        </label>
        <label v-if="group.name === '目录'" class="compile-settings__instruction">
          <span>{{ t('artifacts.wiki.compile.tocInstruction') }}</span>
          <el-input v-model="instruction" type="textarea" :rows="2" maxlength="4000" :disabled="busy" />
        </label>
      </fieldset>
      <p v-if="mode === 'regenerate-toc'">{{ t('artifacts.wiki.compile.regenerateNote') }}</p>
      <p v-if="mode === 'adjust-writing'">{{ t('artifacts.wiki.compile.adjustNote') }}</p>
    </form>
    <template #footer>
      <el-button :disabled="busy" @click="reset">{{ t('artifacts.wiki.compile.resetDefaults') }}</el-button>
      <el-button :disabled="busy" @click="emit('close')">{{ t('common.cancel') }}</el-button>
      <el-button type="primary" :loading="busy" :disabled="!valid" @click="submit">{{ submitLabel }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { t } from '@/locales/t'
import type { WikiCompileAction, WikiCompileConfig, WikiCompileSettings } from '@/types/artifacts'

type Mode = 'start' | 'rewrite' | Extract<WikiCompileAction, 'recluster' | 'generate-toc' | 'regenerate-toc' | 'adjust-writing'>
type Field = { key: string; label: string; step?: number }
const props = defineProps<{ settings: WikiCompileSettings; mode: Mode; busy: boolean;
  rewriteScope?: { machine_pages: number; manual_pages: number; missing_pages: number } }>()
const emit = defineEmits<{
  close: []
  submit: [config: WikiCompileConfig, directoryInstruction?: string]
}>()
const groups: { name: string; nameKey: string; fields: Field[] }[] = [
  { name: '聚类', nameKey: 'artifacts.wiki.compile.groupCluster', fields: [
    { key: 'cluster.assignment_threshold', label: 'artifacts.wiki.compile.clusterThreshold', step: 0.01 },
    { key: 'cluster.merge_threshold', label: 'artifacts.wiki.compile.mergeThreshold', step: 0.01 },
    { key: 'cluster.max_cluster_size', label: 'artifacts.wiki.compile.maxClusterSize' },
  ] },
  { name: '目录', nameKey: 'artifacts.wiki.compile.groupToc', fields: [
    { key: 'toc_top_clusters', label: 'artifacts.wiki.compile.tocTopClusters' },
    { key: 'toc_target_pages', label: 'artifacts.wiki.compile.tocTargetPages' },
  ] },
  { name: '正文写作', nameKey: 'artifacts.wiki.compile.groupWriting', fields: [
    { key: 'writing_units_per_cluster', label: 'artifacts.wiki.compile.unitsPerCluster' },
    { key: 'pages_per_batch', label: 'artifacts.wiki.compile.pagesPerBatch' },
  ] },
  { name: '系统专页', nameKey: 'artifacts.wiki.compile.groupSpecial', fields: [
    { key: 'special_page_limits.glossary', label: 'artifacts.wiki.compile.glossaryLimit' },
    { key: 'special_page_limits.open_question', label: 'artifacts.wiki.compile.openQuestionLimit' },
  ] },
]
const titles: Record<Mode, string> = {
  start: 'artifacts.wiki.compile.titleCluster', recluster: 'artifacts.wiki.compile.titleCluster',
  'generate-toc': 'artifacts.wiki.compile.titleToc', 'regenerate-toc': 'artifacts.wiki.compile.titleToc',
  'adjust-writing': 'artifacts.wiki.compile.titleWriting', rewrite: 'artifacts.wiki.compile.titleWriting',
}
const submitLabels: Record<Mode, string> = {
  start: 'artifacts.wiki.compile.submitStart', recluster: 'artifacts.wiki.compile.submitRecluster',
  'generate-toc': 'artifacts.wiki.compile.submitGenerateToc', 'regenerate-toc': 'artifacts.wiki.compile.submitRegenerateToc',
  'adjust-writing': 'artifacts.wiki.compile.submitSaveSettings', rewrite: 'artifacts.wiki.compile.submitRewrite',
}
const title = computed(() => t(titles[props.mode]))
const submitLabel = computed(() => t(submitLabels[props.mode]))
const copy = (config: WikiCompileConfig): WikiCompileConfig => JSON.parse(JSON.stringify(config))
const values = ref(copy(props.settings.config))
const instruction = ref(props.settings.directory_instruction)
const automatic = ref(values.value.toc_target_pages === null)
const visibleGroups = computed(() => groups.filter(group => {
  if (props.mode === 'start' || props.mode === 'recluster') return group.name === '聚类'
  if (props.mode === 'generate-toc' || props.mode === 'regenerate-toc') return group.name === '目录'
  return group.name === '正文写作' || group.name === '系统专页'
}))

function fieldValue(config: WikiCompileConfig, path: string): number | undefined {
  const [section, key] = path.split('.')
  const value = config[section as keyof WikiCompileConfig]
  return (key ? (value as Record<string, number>)[key] : value as number | null) ?? undefined
}

function getValue(key: string): number | undefined { return fieldValue(values.value, key) }

function setValue(path: string, value?: number): void {
  const [section, key] = path.split('.')
  const config = values.value as unknown as Record<string, number | null | Record<string, number | undefined> | undefined>
  if (key) (config[section] as Record<string, number | undefined>)[key] = value
  else config[section] = value
}

function setAutomatic(enabled: boolean): void {
  automatic.value = enabled
  values.value.toc_target_pages = enabled ? null : 20
}

const valid = computed(() => groups.every(group => group.fields.every(field => {
  if (field.key === 'toc_target_pages' && automatic.value) return true
  const value = getValue(field.key)
  const [min, max] = props.settings.limits[field.key] ?? [-Infinity, Infinity]
  return value !== undefined && Number.isFinite(value) && value >= min && value <= max &&
    (field.step !== undefined || Number.isInteger(value))
})))

function reset(): void {
  for (const group of visibleGroups.value) for (const field of group.fields) {
    setValue(field.key, fieldValue(props.settings.defaults, field.key))
  }
  if (visibleGroups.value.some(group => group.name === '目录')) setAutomatic(props.settings.defaults.toc_target_pages === null)
}

function submit(): void {
  if (props.busy || !valid.value) return
  const config = copy(values.value)
  if (automatic.value) config.toc_target_pages = null
  const includeDirectory = props.mode === 'generate-toc' || props.mode === 'regenerate-toc'
  emit('submit', config, includeDirectory ? instruction.value : undefined)
}
</script>

<style scoped>
.compile-settings { display: grid; gap: 12px; }
.compile-settings fieldset { margin: 0; padding: 10px; display: grid; gap: 8px; border: 1px solid var(--el-border-color-light); border-radius: 6px; }
.compile-settings legend { font-weight: 600; }
.compile-settings label { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.compile-settings label > span { min-width: 8em; }
.compile-settings__instruction { align-items: flex-start; }
.compile-settings__instruction .el-textarea { flex: 1 1 240px; }
.compile-settings p { margin: 0; }
</style>
