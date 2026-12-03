<template>
  <el-dialog :model-value="true" title="审阅页面更新" width="min(1060px, 96vw)"
    :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="emit('close')">
    <div class="review" v-loading="loading">
      <label v-if="batches.length > 1" class="review__batch">
        <span>编译批次</span>
        <el-select v-model="batchId" :disabled="saving">
          <el-option v-for="batch in batches" :key="batch.batch_id" :value="batch.batch_id"
            :label="`${formatDate(batch.created_at)} · ${batch.candidate_count} 页`" />
        </el-select>
      </label>
      <el-alert v-if="error" :title="error" type="error" :closable="false" />
      <div v-if="candidates.length" class="review__layout">
        <nav class="review__pages" aria-label="页面更新建议">
          <button v-for="item in candidates" :key="item.candidate_id" type="button" :disabled="saving"
            :aria-pressed="selectedId === item.candidate_id" @click="select(item.candidate_id)">
            <span>{{ item.title }}</span><small>{{ labels[item.status] }}</small>
          </button>
        </nav>
        <section v-if="detail" class="review__detail" data-test="wiki-page-candidate-detail">
          <header>
            <strong>{{ detail.title }}</strong>
            <el-tag size="small" effect="plain">{{ labels[detail.status] }}</el-tag>
          </header>
          <p v-if="detail.status === 'stale'">原草稿或页型定义已变化，请重新生成后再审阅。</p>
          <p v-if="detail.status === 'unavailable'">批次处于失败或取消状态，建议仅供查看。</p>
          <div class="review__comparison">
            <section v-for="{ side, heading } in sides" :key="side">
              <h3>{{ heading }}</h3>
              <dl v-if="changedTitle || changedType">
                <template v-if="changedTitle"><dt>标题</dt><dd>{{ detail[side].title }}</dd></template>
                <template v-if="changedType"><dt>页型</dt><dd>{{ detail[side].page_type }}</dd></template>
              </dl>
              <pre>{{ detail[side].body_md }}</pre>
              <details v-if="changedMetadata"><summary>页面属性</summary><pre>{{ pretty(detail[side].frontmatter) }}</pre></details>
              <details v-if="changedProvenance"><summary>来源</summary><pre>{{ pretty(detail[side].provenance) }}</pre></details>
            </section>
          </div>
          <details v-if="detail.diff_hunks?.length" class="review__diff">
            <summary>正文逐行差异</summary>
            <pre><span v-for="(line, i) in detail.diff_hunks" :key="i"
              :class="{ added: line.startsWith('+'), removed: line.startsWith('-') }">{{ line || ' ' }}</span></pre>
            <p v-if="detail.diff_truncated">查看上方正文以阅读完整内容。</p>
          </details>
          <ul v-if="detail.diagnostics.length" class="review__issues">
            <li v-for="(issue, index) in detail.diagnostics" :key="index" :class="{ 'is-error': issue.severity === 'error' }">
              {{ issue.severity === 'error' ? '待修复' : '提示' }} · {{ issue.message }}
            </li>
          </ul>
        </section>
      </div>
      <p v-else-if="!loading && !error">该批次没有页面更新建议。</p>
    </div>
    <template #footer>
      <el-button :disabled="saving" @click="emit('close')">关闭</el-button>
      <el-button v-if="detail?.status === 'pending' || detail?.status === 'stale'" :disabled="saving || loading"
        data-test="wiki-page-candidate-keep" @click="decide('keep')">保留原页</el-button>
      <el-button v-if="detail?.status === 'pending'" type="primary" :loading="saving" :disabled="loading"
        data-test="wiki-page-candidate-apply" @click="decide('apply')">应用更新</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useArtifactsApi } from '@/api/artifacts'
import { apiErrorDetail } from '@/api/proxyClient'
import type { WikiPageCandidateBatch, WikiPageCandidateDetail, WikiPageCandidateSummary } from '@/types/artifacts'

const props = defineProps<{ artifactId: string; batches: WikiPageCandidateBatch[] }>()
const emit = defineEmits<{ close: []; applied: [] }>()
const api = useArtifactsApi()
const labels: Record<WikiPageCandidateSummary['status'], string> = {
  pending: '待确认', applied: '已应用', kept: '已保留原页', stale: '已过期', unavailable: '仅查看',
}
const sides = [{ side: 'before', heading: '原正文' }, { side: 'after', heading: '建议正文' }] as const
const batchId = ref(props.batches[0]?.batch_id ?? '')
const candidates = ref<WikiPageCandidateSummary[]>([])
const selectedId = ref('')
const detail = ref<WikiPageCandidateDetail>()
const error = ref('')
const loading = ref(false)
const saving = ref(false)
let request = 0

const pretty = (value: unknown): string => JSON.stringify(value, null, 2) ?? ''
const changedTitle = computed(() => detail.value?.before.title !== detail.value?.after.title)
const changedType = computed(() => detail.value?.before.page_type !== detail.value?.after.page_type)
const changedMetadata = computed(() => pretty(detail.value?.before.frontmatter) !== pretty(detail.value?.after.frontmatter))
const changedProvenance = computed(() => pretty(detail.value?.before.provenance) !== pretty(detail.value?.after.provenance))

function formatDate(value: string): string {
  return value ? new Date(value).toLocaleString() : '本轮编译'
}

async function load(preferred?: string): Promise<void> {
  const id = ++request
  const batch = batchId.value
  const artifact = props.artifactId
  loading.value = true
  error.value = ''
  candidates.value = []
  detail.value = undefined
  selectedId.value = ''
  try {
    const result = await api.listWikiPageCandidates(artifact, batch)
    if (id !== request) return
    candidates.value = result.candidates
    const selected = candidates.value.find(item => item.candidate_id === preferred) ??
      candidates.value.find(item => item.status === 'pending') ?? candidates.value[0]
    if (selected) await select(selected.candidate_id)
  } catch (cause) {
    if (id === request) error.value = await apiErrorDetail(cause)
  } finally {
    if (id === request) loading.value = false
  }
}

async function select(candidateId: string): Promise<void> {
  const id = ++request
  loading.value = true
  error.value = ''
  selectedId.value = candidateId
  detail.value = undefined
  try {
    const selected = await api.getWikiPageCandidate(props.artifactId, batchId.value, candidateId)
    if (id === request) detail.value = selected
  } catch (cause) {
    if (id === request) error.value = await apiErrorDetail(cause)
  } finally {
    if (id === request) loading.value = false
  }
}

async function decide(action: 'apply' | 'keep'): Promise<void> {
  const candidate = detail.value
  if (!candidate || saving.value) return
  saving.value = true
  try {
    await api.decideWikiPageCandidate(props.artifactId, batchId.value, candidate.candidate_id,
      action, candidate.expected_updated_at)
    if (action === 'apply') emit('applied')
    ElMessage.success(action === 'apply' ? '已应用到草稿' : '已保留原页')
    await load(candidate.candidate_id)
  } catch (cause) {
    const message = await apiErrorDetail(cause)
    await load(candidate.candidate_id)
    error.value = message
  } finally {
    saving.value = false
  }
}

watch(batchId, () => { if (batchId.value) void load() }, { immediate: true })
</script>

<style scoped>
.review { display: grid; gap: 12px; }
.review__batch { display: flex; align-items: center; gap: 12px; }
.review__batch .el-select { width: 240px; }
.review__layout { display: grid; grid-template-columns: minmax(150px, 1fr) minmax(0, 4fr); gap: 14px; }
.review__pages { display: grid; align-content: start; gap: 4px; max-height: 55vh; overflow: auto; }
.review__pages button { display: grid; gap: 4px; text-align: left; padding: 7px; border: 1px solid transparent; border-radius: 4px; background: transparent; color: inherit; cursor: pointer; overflow-wrap: anywhere; }
.review__pages button[aria-pressed='true'] { border-color: var(--el-color-primary-light-5); background: var(--el-color-primary-light-9); }
.review__pages small { color: var(--el-text-color-secondary); }
.review__detail { min-width: 0; }
.review__detail header { display: flex; align-items: center; gap: 10px; }
.review__comparison { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.review__comparison section { min-width: 0; }
.review__comparison h3 { font-size: 14px; }
.review__comparison dl { display: grid; grid-template-columns: auto 1fr; gap: 4px 8px; }
.review__comparison dd { margin: 0; }
.review pre { padding: 8px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 38vh; overflow: auto; background: var(--el-fill-color-light); border-radius: 4px; }
.review__issues { max-height: 16vh; overflow: auto; }
.review__issues .is-error { color: var(--el-color-danger); }
.review__diff { margin-block: 8px; }
.review__diff pre span { display: block; }
.review__diff .added { background: var(--el-color-success-light-9); }
.review__diff .removed { background: var(--el-color-danger-light-9); }
@media (max-width: 690px) { .review__layout { grid-template-columns: 1fr; } .review__pages { max-height: 140px; } }
</style>
