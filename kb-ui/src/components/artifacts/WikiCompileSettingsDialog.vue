<template>
  <el-dialog :model-value="true" :title="title" width="min(680px, 94vw)" :close-on-click-modal="false"
    :close-on-press-escape="!busy" :show-close="!busy" @close="emit('close')">
    <form class="compile-settings" @submit.prevent="submit">
      <p v-if="mode === 'rewrite' && rewriteScope">
        {{ rewriteScope.machine_pages }} 个机器页将生成待确认的更新，{{ rewriteScope.manual_pages }} 个人工页将保留原文。
        <template v-if="rewriteScope.missing_pages"> 已缺失 {{ rewriteScope.missing_pages }} 页。</template>
      </p>
      <fieldset v-for="group in visibleGroups" :key="group.name">
        <legend>{{ group.name }}</legend>
        <label v-for="field in group.fields" :key="field.key">
          <span>{{ field.label }}</span>
          <el-input-number :model-value="getValue(field.key)"
            :min="settings.limits[field.key]?.[0]" :max="settings.limits[field.key]?.[1]"
            :step="field.step ?? 1" :precision="field.step ? undefined : 0"
            :disabled="busy || (field.key === 'toc_target_pages' && automatic)"
            :aria-label="field.label" @update:model-value="(value: number | undefined) => setValue(field.key, value)" />
          <el-checkbox v-if="field.key === 'toc_target_pages'" :model-value="automatic" :disabled="busy"
            @change="setAutomatic($event === true)">自动</el-checkbox>
        </label>
        <label v-if="group.name === '目录' && mode !== 'start'" class="compile-settings__instruction">
          <span>目录组织说明</span>
          <el-input v-model="instruction" type="textarea" :rows="2" maxlength="4000" :disabled="busy" />
        </label>
      </fieldset>
      <p v-if="mode === 'regenerate-toc'" role="status">{{ rerunLabel }}</p>
    </form>
    <template #footer>
      <el-button :disabled="busy" @click="reset">恢复默认</el-button>
      <el-button :disabled="busy" @click="emit('close')">取消</el-button>
      <el-button type="primary" :loading="busy" :disabled="!valid" @click="submit">{{ title }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { WikiCompileAction, WikiCompileConfig, WikiCompileSettings } from '@/types/artifacts'

type Mode = 'start' | 'rewrite' | Extract<WikiCompileAction, 'recluster' | 'generate-toc' | 'regenerate-toc'>
type Field = { key: string; label: string; step?: number }
const props = defineProps<{ settings: WikiCompileSettings; mode: Mode; busy: boolean;
  rewriteScope?: { machine_pages: number; manual_pages: number; missing_pages: number } }>()
const emit = defineEmits<{
  close: []
  submit: [config: WikiCompileConfig, directoryInstruction?: string]
}>()
const groups: { name: string; fields: Field[] }[] = [
  { name: '聚类', fields: [
    { key: 'cluster.assignment_threshold', label: '聚类归属阈值', step: 0.01 },
    { key: 'cluster.merge_threshold', label: '簇合并阈值', step: 0.01 },
    { key: 'cluster.max_cluster_size', label: '最大簇大小' },
  ] },
  { name: '目录', fields: [
    { key: 'toc_top_clusters', label: '目录输入簇数' },
    { key: 'toc_target_pages', label: '目标页数' },
  ] },
  { name: '正文写作', fields: [
    { key: 'writing_units_per_cluster', label: '每簇写作切片数' },
    { key: 'pages_per_batch', label: '每批页数' },
  ] },
  { name: '系统专页', fields: [
    { key: 'special_page_limits.glossary', label: '术语页上限' },
    { key: 'special_page_limits.open_question', label: '开放问题页上限' },
  ] },
]
const titles: Record<Mode, string> = {
  start: '开始取材和聚类', recluster: '调整参数并重新聚类',
  'generate-toc': '生成目录', 'regenerate-toc': '应用参数',
  rewrite: '沿用目录重新写作',
}
const title = computed(() => titles[props.mode])
const copy = (config: WikiCompileConfig): WikiCompileConfig => JSON.parse(JSON.stringify(config))
const values = ref(copy(props.settings.config))
const instruction = ref(props.settings.directory_instruction)
const automatic = ref(values.value.toc_target_pages === null)
const visibleGroups = computed(() => groups.filter(group => {
  if (props.mode === 'recluster') return group.name === '聚类'
  if (props.mode === 'generate-toc') return group.name !== '聚类'
  if (props.mode === 'rewrite') return group.name === '正文写作' || group.name === '系统专页'
  return true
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

const rerunLabel = computed(() => {
  const changed = (field: Field) => getValue(field.key) !== fieldValue(props.settings.config, field.key)
  if (groups[0].fields.some(changed)) return '将重新聚类并生成目录，原目录可恢复。'
  if (groups[1].fields.some(changed) || instruction.value !== props.settings.directory_instruction) {
    return '将复用有效的聚类并生成目录，原目录可恢复。'
  }
  return '将沿用当前目录和素材选择，确认后应用写作参数。'
})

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
