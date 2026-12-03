<template>
  <div class="wiki-report" data-test="wiki-compile-report">
    <div v-if="errorText" class="wiki-report__error" data-test="wiki-compile-error">
      {{ t('artifacts.compile.failureReason') }}：{{ errorText }}
    </div>
    <dl class="wiki-report__stats">
      <div v-for="row in REPORT_ROWS" :key="row.key" class="wiki-report__stat">
        <template v-if="statValue(row.key) !== null">
          <dt>{{ row.label }}</dt>
          <dd>{{ statValue(row.key) }}</dd>
        </template>
      </div>
    </dl>
    <div v-if="status.failed_toc_pages?.length" class="wiki-report__error">
      <strong>{{ t('artifacts.compile.failedPagesTitle') }}</strong>
      <ul><li v-for="page in status.failed_toc_pages" :key="page.node_id">{{ page.title }}<template v-if="page.failure_reason"> · {{ page.failure_reason }}</template></li></ul>
    </div>
    <div v-if="conflicts.length > 0" class="wiki-report__conflicts" data-test="wiki-compile-conflicts">
      <div class="wiki-report__conflicts-title">
        {{ t('artifacts.compile.conflictsTitle') }}
      </div>
      <div v-for="(c, i) in conflicts" :key="i" class="wiki-report__conflict-row">
        {{ t('artifacts.compile.conflictRow', { key: c.page_key ?? '', manual: c.manual_title ?? '', machine: c.machine_title ?? '' }) }}
      </div>
    </div>
    <p v-if="specialConflicts.length" class="wiki-report__conflicts">{{ t('artifacts.compile.specialConflicts') }} · {{ specialConflicts.join('、') }}</p>
    <p v-if="specialFailures.length" class="wiki-report__error">{{ t('artifacts.compile.specialFailures') }} · {{ specialFailures.join('、') }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { t } from '@/locales/t'
import type { WikiCompileConflict, WikiCompileStatus } from '@/types/artifacts'

/** 报告表格行（key=后端 stats 键；prepare 段与 writing 段合并口径，
 * 端点未带的键不渲染该行）。 */
const REPORT_ROWS = computed(() => [
  { key: 'pages_written', label: t('artifacts.compile.report.pagesWritten') },
  { key: 'reused_pages', label: t('artifacts.compile.report.reusedPages') },
  { key: 'page_candidates', label: t('artifacts.compile.report.pageCandidates') },
  { key: 'special_page_candidates', label: t('artifacts.compile.report.specialPageCandidates') },
  { key: 'unit_count', label: t('artifacts.compile.report.unitCount') },
  { key: 'cluster_count', label: t('artifacts.compile.report.clusterCount') },
  { key: 'embedded_ratio', label: t('artifacts.compile.report.embeddedRatio') },
  { key: 'failed_pages', label: t('artifacts.compile.report.failedPages') },
  { key: 'dropped_pages', label: t('artifacts.compile.report.droppedPages') },
  { key: 'broken_links', label: t('artifacts.compile.report.brokenLinks') },
  { key: 'dangling_pages', label: t('artifacts.compile.report.danglingPages') },
  { key: 'contradiction_pages', label: t('artifacts.compile.report.contradictionPages') },
  { key: 'open_question_pages', label: t('artifacts.compile.report.openQuestionPages') },
  { key: 'open_question_limit', label: t('artifacts.compile.report.openQuestionLimit') },
  { key: 'open_questions_dropped', label: t('artifacts.compile.report.openQuestionsDropped') },
  { key: 'open_question_conflicts', label: t('artifacts.compile.report.openQuestionConflicts') },
  { key: 'glossary_pages', label: t('artifacts.compile.report.glossaryPages') },
  { key: 'glossary_limit', label: t('artifacts.compile.report.glossaryLimit') },
  { key: 'glossary_dropped', label: t('artifacts.compile.report.glossaryDropped') },
  { key: 'glossary_conflicts', label: t('artifacts.compile.report.glossaryConflicts') },
  { key: 'conflicts_n', label: t('artifacts.compile.report.conflictsN') },
])

const props = defineProps<{ status: WikiCompileStatus }>()

/** 失败原因只在 failed 态展示（completed/cancelled 无 error 语义）。 */
const errorText = computed(() => {
  if (String(props.status.state) !== 'failed') return ''
  return props.status.error === 'no_units' ? t('artifacts.compile.noUnitsShort') : (props.status.error ?? '')
})

const conflicts = computed<WikiCompileConflict[]>(() => props.status.conflicts ?? [])
const specialConflicts = computed(() => {
  const value = props.status.stats?.special_page_conflicts
  return Array.isArray(value) ? value : []
})
const specialFailures = computed(() => {
  const value = props.status.stats?.special_page_candidate_failures
  return Array.isArray(value) ? value : []
})

function statValue(key: string): string | number | null {
  const raw = props.status.stats?.[key]
  return raw === undefined || raw === null || raw === '' ? null : (raw as string | number)
}
</script>

<style scoped>
.wiki-report { display: flex; flex-direction: column; gap: 10px; }
.wiki-report__error {
  font-size: 12.5px; color: var(--kb-danger, #ef4444);
  background: var(--kb-danger-soft, rgba(239, 68, 68, 0.1));
  border-radius: 6px; padding: 8px 11px;
}
.wiki-report__stats {
  margin: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 8px;
  padding: 12px; border: 1px solid var(--kb-border-light, #f1f5f9); border-radius: 8px;
  background: var(--kb-bg-card-hover, #f8fafc);
}
.wiki-report__stat {
  display: flex; flex-direction: column; gap: 3px;
  padding: 7px 9px; border-radius: 6px;
  background: var(--kb-bg-card, #fff);
  border: 1px solid var(--kb-border-light, #f1f5f9);
}
.wiki-report__stat dt { font-size: 10.5px; color: var(--kb-text-tertiary); }
.wiki-report__stat dd { margin: 0; font-weight: 600; font-size: 14px; color: var(--kb-text-primary, inherit); }
.wiki-report__conflicts {
  font-size: 12.5px; padding: 9px 11px; border-radius: 6px;
  background: var(--kb-warning-soft, rgba(245, 158, 11, 0.1));
}
.wiki-report__conflicts-title { color: var(--kb-warning, #f59e0b); font-weight: 600; margin-bottom: 5px; }
.wiki-report__conflict-row { padding-left: 12px; color: var(--kb-text-secondary, inherit); }
</style>
