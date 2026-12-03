<template>
  <div class="wiki-compile" data-test="wiki-compile-panel">
    <section v-if="status" class="wiki-compile__sec wiki-compile__flow" data-test="wiki-compile-flow" :aria-label="t('artifacts.compile.flowProgress')">
      <h2 class="wiki-compile__sec-head">{{ t('artifacts.compile.progressTitle') }}</h2>
      <div class="wiki-compile__steps">
        <div
          v-for="(step, index) in compileSteps"
          :key="step"
          class="wiki-compile__step"
          :class="stepClass(index)"
          :aria-current="index === activeStep && !isTerminal ? 'step' : undefined"
        >
          <span class="wiki-compile__step-dot">{{ index < activeStep || state === 'completed' ? '✓' : index + 1 }}</span>
          <span class="wiki-compile__step-label">{{ step }}</span>
        </div>
      </div>
      <p class="wiki-compile__flow-detail" data-test="wiki-compile-flow-detail">{{ flowDetail }}</p>
    </section>

    <!-- ── 区块一：来源绑定（编译取材范围）── -->
    <section class="wiki-compile__sec" data-test="wiki-sources-stage">
      <h2 class="wiki-compile__sec-head">{{ t('artifacts.compile.bindSources') }}</h2>
      <div v-loading="sourcesLoading" class="wiki-compile__sources">
        <div
          v-for="src in sources"
          :key="src.kb_id"
          class="wiki-compile__src"
          data-test="wiki-source-row"
        >
          <div class="wiki-compile__src-main">
            <span class="wiki-compile__src-title" :data-kb="src.kb_id">
              {{ src.kb_title || src.kb_id }}
              <el-tag v-if="src.unreadable" size="small" type="info">{{ t('artifacts.compile.kbUnreadable') }}</el-tag>
            </span>
            <span class="wiki-compile__dirs">
              <el-tag v-if="directoriesOf(src).length === 0" size="small" type="info" effect="plain">{{ t('artifacts.compile.wholeKb') }}</el-tag>
              <el-tag v-for="d in directoriesOf(src)" :key="d" size="small" effect="plain">{{ d }}</el-tag>
            </span>
          </div>
          <el-tag size="small" :type="dirtyBadge(src.dirty).type" data-test="wiki-source-dirty">
            {{ dirtyBadge(src.dirty).text }}
          </el-tag>
          <el-button v-if="sourcesEditable" size="small" text type="danger" data-test="wiki-source-delete" @click="removeSource(src)">{{ t('artifacts.compile.unbind') }}</el-button>
        </div>
        <p v-if="!sourcesLoading && sources.length === 0" class="wiki-compile__empty">
          {{ t('artifacts.compile.noSources') }}
        </p>
      </div>
      <!-- 添加表单：域 → KB 级联 → 目录（手输路径数组；留空=全库） -->
      <div v-if="sourcesEditable" class="wiki-compile__add" data-test="wiki-source-form">
        <el-select v-model="addDomain" class="wiki-compile__add-domain" data-test="wiki-source-domain" :placeholder="t('artifacts.compile.selectDomain')">
          <el-option v-for="d in domainStore.enabledDomains" :key="d.domain_id" :value="d.domain_id" :label="d.domain_id" />
        </el-select>
        <el-select v-model="addKbId" class="wiki-compile__add-kb" data-test="wiki-source-kb"
          :loading="kbsLoading" :placeholder="t('artifacts.compile.selectKb')">
          <el-option v-for="kb in kbs" :key="kb.id" :value="kb.id" :label="kb.name" />
        </el-select>
        <el-input-tag v-model="addDirs" class="wiki-compile__add-dirs" data-test="wiki-source-dirs"
          :placeholder="t('artifacts.compile.dirsPlaceholder')" />
        <el-button type="primary" size="small" :loading="savingSource" :disabled="!addDomain || !addKbId"
          data-test="wiki-source-save" @click="saveSource">{{ t('artifacts.compile.bind') }}</el-button>
      </div>
    </section>

    <!-- ── 区块三：脏标记横幅（任一源 dirty → 建议重编译；常显于编译区块上方）── -->
    <el-alert
      v-if="anyDirty"
      type="warning"
      :closable="false"
      :title="t('artifacts.compile.dirtyTitle')"
      :description="t('artifacts.compile.dirtyDesc')"
      data-test="wiki-dirty-banner"
    />

    <section class="wiki-compile__sec" data-test="wiki-clustering-stage">
      <h2 class="wiki-compile__sec-head">{{ t('artifacts.compile.clusterStage') }}</h2>
      <div v-if="state === 'preparing'" class="wiki-compile__phase" data-test="wiki-compile-preparing">
        <el-icon class="is-loading"><Loading /></el-icon>
        <span>{{ t('artifacts.compile.gathering') }}</span>
        <el-button v-if="canWrite" size="small" text type="danger" data-test="wiki-compile-cancel" @click="cancelCompile">{{ t('common.cancel') }}</el-button>
      </div>
      <div v-else-if="state === 'awaiting_clusters'" class="wiki-compile__review" data-test="wiki-cluster-review">
        <div class="wiki-compile__review-head">
          <strong>{{ t('artifacts.compile.clusterResults') }}</strong>
          <span>{{ t('artifacts.compile.clusterSummary', { units: status?.stats?.unit_count ?? 0, clusters: status?.clusters?.length ?? 0 }) }}</span>
          <el-button v-if="canWrite" type="primary" size="small" :disabled="workflowBusy"
            data-test="wiki-recluster" @click="openSettings('recluster')">{{ t('artifacts.compile.recluster') }}</el-button>
        </div>
        <el-table :data="visibleClusters" row-key="cluster_id" size="small">
          <el-table-column prop="label" :label="t('artifacts.compile.colTopic')" />
          <el-table-column prop="members" :label="t('artifacts.compile.colUnits')" width="90" />
        </el-table>
        <el-pagination v-if="(status?.clusters?.length ?? 0) > clusterPageSize" v-model:current-page="clusterPage"
          :total="status?.clusters?.length ?? 0" :page-size="clusterPageSize" layout="prev, pager, next" />
      </div>
      <div v-else-if="!IN_FLIGHT.has(state)" class="wiki-compile__idle">
        <el-tooltip
          v-if="canWrite"
          :disabled="sources.length > 0"
          :content="t('artifacts.compile.bindFirst')"
          placement="top"
        >
          <span>
            <el-button
              type="primary"
              :loading="starting"
              :disabled="sources.length === 0 || workflowBusy"
              data-test="wiki-compile-start"
              @click="startCompile()"
            >{{ t('artifacts.compile.start') }}</el-button>
          </span>
        </el-tooltip>
        <el-button v-if="canWrite" size="small" :disabled="!sources.length || workflowBusy"
          data-test="wiki-cluster-settings" @click="openSettings('start')">{{ t('artifacts.compile.clusterSettings') }}</el-button>
      </div>
      <p v-else-if="status?.stats?.cluster_count !== undefined" class="wiki-compile__hint">
        {{ t('artifacts.compile.clusteredHint', { n: status.stats.cluster_count }) }}
      </p>
    </section>

    <slot name="page-types" />

    <section class="wiki-compile__sec wiki-compile__directory" data-test="wiki-directory-stage">
      <header class="wiki-compile__directory-head">
        <div class="wiki-compile__directory-heading">
          <h2 class="wiki-compile__sec-head">{{ t('artifacts.compile.tocStage') }}</h2>
          <p v-if="state === 'awaiting_toc' && status?.toc_candidate && status.compile_config_snapshot"
            class="wiki-compile__directory-summary">
            {{ t('artifacts.compile.tocTarget', { pages: String(status.compile_config_snapshot.toc_target_pages ?? t('artifacts.compile.auto')) }) }}
            <template v-if="status.stats?.folded_cluster_count"> · {{ t('artifacts.compile.foldedSummary', { n: Number(status.stats.folded_cluster_count), m: Number(status.stats.folded_unit_count) }) }}</template>
          </p>
        </div>
        <div v-if="directoryAction && canWrite" class="wiki-compile__directory-actions" data-test="wiki-directory-actions">
          <el-button v-if="state === 'awaiting_toc'" text size="small" :disabled="workflowBusy"
            @click="advance('back-to-clusters')">{{ t('artifacts.compile.backToPageTypes') }}</el-button>
          <el-button v-if="state === 'awaiting_clusters'" text size="small" :disabled="workflowBusy"
            @click="cancelCompile">{{ t('artifacts.compile.cancelCompile') }}</el-button>
          <el-button size="small" :disabled="workflowBusy" data-test="wiki-directory-settings"
            @click="openSettings(directoryAction)">{{ t('artifacts.compile.tocSettings') }}</el-button>
          <el-button v-if="directoryAction === 'generate-toc'" type="primary" size="small"
            data-test="wiki-generate-toc" :disabled="workflowBusy" @click="generateDirectory(directoryAction)">{{ t('artifacts.compile.generateToc') }}</el-button>
          <el-button v-else class="wiki-compile__directory-regenerate" type="primary" plain size="small"
            data-test="wiki-regenerate-toc" :disabled="workflowBusy"
            @click="generateDirectory(directoryAction)">{{ t('artifacts.compile.regenerateToc') }}</el-button>
        </div>
      </header>
      <div v-if="state === 'generating_toc'" class="wiki-compile__phase" data-test="wiki-compile-preparing">
        <el-icon class="is-loading"><Loading /></el-icon>
        <span>{{ t('artifacts.compile.generatingToc') }}</span>
        <el-button v-if="canWrite" size="small" text type="danger" data-test="wiki-compile-cancel" @click="cancelCompile">{{ t('common.cancel') }}</el-button>
      </div>
      <div v-if="status?.previous_candidate" class="wiki-compile__previous-directory">
        <details>
          <summary>{{ t('artifacts.compile.viewPreviousToc') }}</summary>
          <!-- @vue-generic {WikiCandidateLeaf} -->
          <WikiDirectoryTree :nodes="status.previous_candidate.toc.nodes">
            <template #page="{ page }"><span>{{ page.title || t('artifacts.compile.unnamedPage') }}</span></template>
          </WikiDirectoryTree>
        </details>
        <div v-if="canWrite">
          <el-button size="small" :disabled="workflowBusy" data-test="wiki-restore-toc"
            @click="restoreCandidate">{{ t('artifacts.compile.usePreviousToc') }}</el-button>
        </div>
      </div>
      <p v-if="state === 'awaiting_toc' && status?.rebuild" class="wiki-compile__hint">
        {{ t('artifacts.compile.rebuildHint') }}
      </p>
      <WikiCandidateEditor
        v-if="state === 'awaiting_toc' && status?.toc_candidate"
        ref="candidateEditor"
        :key="status.batch_id"
        :candidate="status.toc_candidate"
        :clusters="status.toc_clusters ?? []"
        :page-types="status.toc_page_types ?? []"
        :type-labels="status.toc_type_labels ?? {}"
        :existing-pages="status.toc_existing_pages ?? []"
        :can-write="canWrite"
        :busy="workflowBusy || !!settingsView"
        @save="saveCandidate"
        @confirm="confirmToc"
        @cancel="cancelCompile"
      >
        <template v-if="status.compile_config_snapshot" #writing-settings>
          <el-button size="small" :disabled="workflowBusy || !!settingsView" data-test="wiki-writing-settings"
            @click="openSettings('adjust-writing')">{{ t('artifacts.compile.writingSettings') }}</el-button>
        </template>
      </WikiCandidateEditor>
      <WikiTocEditor
        v-else-if="state === 'awaiting_toc' && status?.toc"
        :key="status.batch_id"
        :toc="status.toc"
        :can-write="canWrite"
        :busy="confirming"
        @confirm="confirmToc"
        @cancel="cancelCompile"
      />
      <p v-else-if="state !== 'awaiting_clusters' && state !== 'generating_toc'" class="wiki-compile__hint">{{ state === 'writing' || state === 'completed' || state === 'awaiting_rebuild_apply'
        ? t('artifacts.compile.tocConfirmed') : t('artifacts.compile.tocReadyHint') }}</p>
    </section>

    <section class="wiki-compile__sec" data-test="wiki-result-stage">
      <h2 class="wiki-compile__sec-head">{{ t('artifacts.compile.resultStage') }}</h2>
      <div v-if="state === 'writing'" class="wiki-compile__phase" data-test="wiki-compile-writing">
        <el-icon class="is-loading"><Loading /></el-icon>
        <span data-test="wiki-compile-writing-progress">
          {{ flowDetail }}
        </span>
        <el-button
          v-if="canWrite"
          size="small"
          text
          type="danger"
          :loading="cancelling"
          data-test="wiki-compile-cancel"
          @click="cancelCompile"
        >{{ t('common.cancel') }}</el-button>
      </div>
      <p v-if="state === 'writing' && status?.compile_config_snapshot" class="wiki-compile__hint">
        {{ t('artifacts.compile.batchHint', { pages: status.compile_config_snapshot.pages_per_batch, units: status.compile_config_snapshot.writing_units_per_cluster }) }}
      </p>
      <div v-if="state === 'awaiting_rebuild_apply'" class="wiki-compile__review" data-test="wiki-rebuild-decision">
        <el-alert :title="t('artifacts.compile.partialFailure')" type="warning" :closable="false" />
        <ul>
          <li v-for="page in status?.failed_toc_pages ?? []" :key="page.node_id">{{ page.title }}</li>
        </ul>
        <p class="wiki-compile__hint">{{ t('artifacts.compile.applyRebuildHint') }}</p>
        <div v-if="canWrite" class="wiki-compile__idle">
          <el-button size="small" :disabled="workflowBusy" @click="cancelCompile">{{ t('artifacts.compile.keepOldDraft') }}</el-button>
          <el-button size="small" type="primary" :loading="applyingRebuild" :disabled="workflowBusy"
            data-test="wiki-rebuild-apply" @click="applyRebuild">{{ t('artifacts.compile.applyResults') }}</el-button>
        </div>
      </div>
      <div v-if="canWrite && (status?.can_rewrite || status?.page_candidate_batches?.length)" class="wiki-compile__idle">
        <el-button v-if="canWrite && status?.can_rewrite" :disabled="workflowBusy" size="small"
          data-test="wiki-rewrite-pages" @click="openSettings('rewrite')">{{ t('artifacts.compile.rewrite') }}</el-button>
        <el-button v-if="canWrite && status?.page_candidate_batches?.length" size="small"
          data-test="wiki-review-page-candidates" @click="reviewingCandidates = true">{{ t('artifacts.compile.reviewUpdates') }}</el-button>
      </div>
      <WikiCompileReport v-if="status && isTerminal" :status="status" />
      <slot name="result" />
    </section>
    <WikiCompileSettingsDialog v-if="settingsView && settingsMode" :settings="settingsView" :mode="settingsMode"
      :rewrite-scope="status?.rewrite_scope"
      :busy="workflowBusy" @close="settingsView = null" @submit="submitSettings" />
    <WikiPageCandidateReview v-if="reviewingCandidates && status?.page_candidate_batches?.length"
      :artifact-id="artifactId" :batches="status.page_candidate_batches"
      @close="reviewingCandidates = false" @applied="emit('changed')" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Loading } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useArtifactsApi } from '@/api/artifacts'
import { useKbApi } from '@/api/kb'
import { apiErrorDetail } from '@/api/proxyClient'
import { useDomainStore } from '@/stores/domain'
import { t } from '@/locales/t'
import { usePolling } from '@/composables/usePolling'
import WikiCompileReport from './WikiCompileReport.vue'
import WikiCandidateEditor from './WikiCandidateEditor.vue'
import WikiCompileSettingsDialog from './WikiCompileSettingsDialog.vue'
import WikiPageCandidateReview from './WikiPageCandidateReview.vue'
import WikiDirectoryTree from './WikiDirectoryTree.vue'
import WikiTocEditor from './WikiTocEditor.vue'
import type { KbSummary } from '@/types/kb'
import type { WikiCandidateLeaf, WikiCompileAction, WikiCompileConfig, WikiCompileSettings, WikiCompileStagePayload,
  WikiCompileStatus, WikiDiagnostic, WikiSource, WikiTocSection, WikiTocTree } from '@/types/artifacts'

/** 轮询周期（批次3 口径：5s）。 */
const POLL_MS = 5000
const compileSteps = computed(() => [
  t('artifacts.compile.stepGather'), t('artifacts.compile.stepCluster'), t('artifacts.compile.stepToc'),
  t('artifacts.compile.stepConfirmToc'), t('artifacts.compile.stepWrite'), t('artifacts.compile.stepFinish'),
])
const IN_FLIGHT = new Set(['preparing', 'awaiting_clusters', 'generating_toc', 'awaiting_toc', 'writing', 'awaiting_rebuild_apply'])
const TERMINAL = new Set(['completed', 'failed', 'cancelled'])
/** 轮询态=preparing/writing——**不含 awaiting_toc**：该态服务端在等用户
 * 输入无状态变化，轮询响应会以新 toc 引用重置编辑器、静默清空半程编辑。 */
const POLL_STATES = new Set(['preparing', 'generating_toc', 'writing'])

const props = defineProps<{
  artifactId: string
  canWrite: boolean
  /** 乐观锁令牌（artifact.updated_at）——写操作随请求携带。 */
  expectedUpdatedAt?: string
}>()

const emit = defineEmits<{ changed: []; 'state-changed': [state: string] }>()

const api = useArtifactsApi()
const kbApi = useKbApi()
const domainStore = useDomainStore()

// ── 来源绑定 ──
const sources = ref<WikiSource[]>([])
const sourcesLoading = ref(false)
const addDomain = ref('')
const addKbId = ref('')
const addDirs = ref<string[]>([])
const kbs = ref<KbSummary[]>([])
const kbsLoading = ref(false)
const savingSource = ref(false)

// ── 编译状态 ──
const status = ref<WikiCompileStatus | null>(null)
/** 状态落地序号（过期响应防护，审查 I-1）：applyStatus/制品切换时推进
 * ——发起时捕获旧值的迟到响应（旧制品慢响应/动作后的旧轮询）一律丢弃。 */
let statusEpoch = 0
const starting = ref(false)
const confirming = ref(false)
const savingCandidate = ref(false)
const cancelling = ref(false)
const advancing = ref(false)
const loadingSettings = ref(false)
const candidateEditor = ref<InstanceType<typeof WikiCandidateEditor> | null>(null)
type DirectoryAction = 'generate-toc' | 'regenerate-toc'
type SettingsMode = 'start' | 'recluster' | DirectoryAction | 'adjust-writing' | 'rewrite'
const settingsMode = ref<SettingsMode>()
const settingsView = ref<WikiCompileSettings | null>(null)
const reviewingCandidates = ref(false)
watch(() => props.artifactId, () => { reviewingCandidates.value = false; settingsView.value = null })
const clusterPage = ref(1)
const clusterPageSize = 10
const visibleClusters = computed(() => (status.value?.clusters ?? []).slice(
  (clusterPage.value - 1) * clusterPageSize, clusterPage.value * clusterPageSize))
watch(() => status.value?.batch_id, () => { clusterPage.value = 1 })
const applyingRebuild = ref(false)
const workflowBusy = computed(() => starting.value || confirming.value || savingCandidate.value ||
  cancelling.value || advancing.value || loadingSettings.value || applyingRebuild.value)

const state = computed(() => String(status.value?.state ?? ''))
const directoryAction = computed<DirectoryAction | undefined>(() => {
  if (state.value === 'awaiting_clusters') return 'generate-toc'
  if (state.value === 'awaiting_toc' && status.value?.toc_candidate) return 'regenerate-toc'
})
const sourcesEditable = computed(() => props.canWrite && (!IN_FLIGHT.has(state.value) || state.value === 'awaiting_clusters'))
watch(state, value => emit('state-changed', value))
const isTerminal = computed(() => TERMINAL.has(state.value))
const anyDirty = computed(() => sources.value.some(s => s.dirty === true))
const activeStep = computed(() => {
  const phase = status.value?.phase
  if (state.value === 'completed') return compileSteps.value.length
  if (state.value === 'awaiting_toc') return 3
  if (state.value === 'awaiting_clusters' || state.value === 'generating_toc') return 2
  if (state.value === 'awaiting_rebuild_apply') return 5
  if (state.value === 'writing') return phase === 'quality_check' || phase === 'finishing' ? 5 : 4
  if (phase === 'clustering') return 1
  if (phase === 'toc_generation') return 2
  if (phase === 'awaiting_toc') return 3
  if (phase === 'writing_pages') return 4
  if (phase === 'quality_check' || phase === 'finishing') return 5
  return 0
})
const flowDetail = computed(() => {
  if (state.value === 'completed') return t('artifacts.compile.done')
  if (state.value === 'failed' && status.value?.error === 'no_units') {
    return t('artifacts.compile.noUnitsDetail')
  }
  if (state.value === 'failed') return t('artifacts.compile.failedDetail')
  if (state.value === 'cancelled') return t('artifacts.compile.cancelledDetail')
  if (state.value === 'awaiting_rebuild_apply') return t('artifacts.compile.rebuildPendingDetail')
  if (state.value === 'awaiting_toc') return t('artifacts.compile.tocReadyDetail')
  if (state.value === 'awaiting_clusters') return t('artifacts.compile.clustersReadyDetail')
  if (state.value === 'generating_toc') return t('artifacts.compile.generatingTocDetail')
  if (state.value === 'writing') {
    if (status.value?.phase === 'quality_check') return t('artifacts.compile.qualityCheckingDetail')
    if (status.value?.phase === 'finishing') return t('artifacts.compile.finishingDetail')
    const batch = status.value?.progress?.batch
    return t('artifacts.compile.writingDetail', {
      suffix: batch && batch !== '0/0' ? ` · ${t('artifacts.compile.batch')} ${batch}` : '',
      pages: status.value?.progress?.pages_done ?? 0,
    })
  }
  if (status.value?.phase === 'clustering') return t('artifacts.compile.gatheredClusteringDetail')
  if (status.value?.phase === 'toc_generation') return t('artifacts.compile.clustersGeneratingTocDetail')
  return t('artifacts.compile.readingUnitsDetail')
})

function stepClass(index: number): string {
  if (state.value === 'completed' || index < activeStep.value) return 'is-done'
  if (index === activeStep.value) return state.value === 'failed' || state.value === 'cancelled'
    ? 'is-stopped' : 'is-current'
  return 'is-pending'
}

/** 轮询（复用 usePolling：unmount 自动 clearInterval；启停唯一入口=
 * syncPolling）。 */
const { start: startPolling, stop: stopPolling } = usePolling(fetchStatus, POLL_MS, {
  immediate: false,
  shouldRun: () => props.canWrite && POLL_STATES.has(state.value),
})

/** 轮询单例编排（applyStatus 统一驱动）：pollRunning 守卫防每次状态落地
 * 重置 interval 节拍；制品切换后重取落态即在此**重启**（定时器已被上一
 * 制品的终态停掉——只靠 gate 不会复活，审查 MEDIUM）。初值=true 对齐
 * composable 挂载即自动 start 的事实——首个非轮询态落地即拆空转 interval
 * （审查 Minor#4：no-op 定时器每 5s 空转）。 */
let pollRunning = true
function syncPolling(): void {
  const want = props.canWrite && POLL_STATES.has(state.value)
  if (want === pollRunning) return
  pollRunning = want
  if (want) startPolling()
  else stopPolling()
}

onMounted(() => {
  addDomain.value = domainStore.currentDomain
  void loadSources()
  if (props.canWrite) void fetchStatus()
  else syncPolling()   // viewer：拆掉挂载自动起的空转 interval
})

/** 制品切换（路由复用组件不重挂）→ 推进 epoch+重置一切并重取；重取落态
 * 经 applyStatus → syncPolling 按新制品状态重启轮询。 */
watch(() => props.artifactId, () => {
  statusEpoch += 1
  status.value = null
  sources.value = []
  void loadSources()
  if (props.canWrite) void fetchStatus()
})

const directoriesOf = (src: WikiSource): string[] => src.scope?.directories ?? []

/** dirty 三态徽标（null=不可读库，显示「未知」——不泄露库内容变化信号）。 */
function dirtyBadge(dirty: boolean | null | undefined): { type: 'warning' | 'success' | 'info'; text: string } {
  if (dirty === true) return { type: 'warning', text: t('artifacts.compile.sourceChanged') }
  if (dirty === false) return { type: 'success', text: t('artifacts.compile.upToDate') }
  return { type: 'info', text: t('artifacts.compile.unknown') }
}

async function loadSources(): Promise<void> {
  sourcesLoading.value = true
  try {
    sources.value = await api.listWikiSources(props.artifactId)
  } catch (error) {
    sources.value = []
    ElMessage.error(`${t('artifacts.compile.loadSourcesFailed')}：${await apiErrorDetail(error)}`)
  } finally {
    sourcesLoading.value = false
  }
}

/** 域 → KB 级联（listKbs 必须传 domain；失败静默退化为空下拉，不挡面板）。 */
watch(addDomain, (domain) => {
  addKbId.value = ''
  if (!domain) { kbs.value = []; return }
  kbsLoading.value = true
  kbApi.listKbs(domain)
    .then(rows => { kbs.value = rows })
    .catch(() => { kbs.value = [] })
    .finally(() => { kbsLoading.value = false })
})

async function saveSource(): Promise<void> {
  savingSource.value = true
  try {
    await api.upsertWikiSource(props.artifactId, {
      kb_id: addKbId.value,
      directories: addDirs.value.map(d => d.trim()).filter(Boolean),
      expected_updated_at: props.expectedUpdatedAt,
    })
    ElMessage.success(t('artifacts.compile.sourceBound'))
    addKbId.value = ''
    addDirs.value = []
    emit('changed')   // 绑定写 touch 制品——必须刷新乐观锁令牌
    await loadSources()
  } catch (error) { await actionFailed(t('artifacts.compile.bindFailed'), error) } finally {
    savingSource.value = false
  }
}

async function removeSource(src: WikiSource): Promise<void> {
  try {
    await ElMessageBox.confirm(
      t('artifacts.compile.unbindConfirm', { name: src.kb_title || src.kb_id }),
      t('artifacts.compile.unbindSource'), { type: 'warning' })
  } catch { return }
  try {
    await api.deleteWikiSource(props.artifactId, src.kb_id, props.expectedUpdatedAt)
    ElMessage.success(t('artifacts.compile.unbound'))
    emit('changed')   // 解绑同 touch 制品
    await loadSources()
  } catch (error) { await actionFailed(t('artifacts.compile.unbindFailed'), error) }
}

/** 状态落地：syncPolling 统一启停（awaiting_toc/终态停，preparing/writing
 * 跑）；从在飞态观测到终态时 emit changed（M4 铁律：编译页写推进乐观锁
 * 令牌——不刷新则编辑器旧令牌首次保存必 409）+ 刷新来源（编译后指纹
 * 对齐，dirty 徽标归零）。 */
function applyStatus(next: WikiCompileStatus): void {
  const wasInFlight = IN_FLIGHT.has(state.value)
  status.value = next
  statusEpoch += 1   // 新状态落地——发起于旧 epoch 的在飞轮询作废（I-1）
  syncPolling()
  if (TERMINAL.has(String(next.state)) && wasInFlight) {
    emit('changed')
    void loadSources()
  }
}

/** 拉取编译状态（轮询与首拉共用）：发起时捕获制品 id + epoch，响应回来
 * 双比对——旧制品慢响应/动作后旧轮询一律丢弃（审查 I-1）。 */
async function fetchStatus(): Promise<void> {
  const aid = props.artifactId
  const epoch = statusEpoch
  const stale = (): boolean => aid !== props.artifactId || epoch !== statusEpoch
  try {
    const next = await api.compileStatus(aid)
    if (stale()) return
    applyStatus(next)
  } catch (error) {
    if (stale()) return
    if (errorCode(error) === 'compile_not_found') {
      status.value = null   // 从未编译（无批）→ idle
      syncPolling()         // 拆挂载自动起的 interval（Minor#4）
      return
    }
    // 轮询连续失败不刷屏：停下提示一次，待用户操作/刷新页面恢复
    pollRunning = false; stopPolling()
    ElMessage.error(`${t('artifacts.compile.getProgressFailed')}：${await apiErrorDetail(error)}`)
  }
}

async function startCompile(settings?: Pick<WikiCompileStagePayload, 'config' | 'schema_token'>): Promise<boolean> {
  starting.value = true
  try {
    const res = settings ? await api.startCompile(props.artifactId, props.expectedUpdatedAt, settings)
      : await api.startCompile(props.artifactId, props.expectedUpdatedAt)
    applyStatus({ batch_id: res.batch_id, state: res.state })
    if (settings) emit('changed')
    return true
  } catch (error) {
    await actionFailed(t('artifacts.compile.startFailed'), error)
    return false
  } finally {
    starting.value = false
  }
}

async function saveCandidate(toc: WikiTocTree<WikiCandidateLeaf>): Promise<boolean> {
  const current = status.value
  if (!current?.toc_version) return false
  const artifactId = props.artifactId
  savingCandidate.value = true
  try {
    const next = await api.saveWikiCandidate(artifactId, {
      batch_id: current.batch_id, toc_version: current.toc_version, toc,
    })
    if (artifactId === props.artifactId && status.value?.batch_id === current.batch_id) {
      applyStatus({ ...current, ...next })
      ElMessage.success(t('artifacts.compile.candidateSaved'))
      return true
    }
    return false
  } catch (error) {
    await actionFailed(t('artifacts.compile.saveCandidateFailed'), error)
    return false
  } finally {
    savingCandidate.value = false
  }
}

async function loadSettings(mode: SettingsMode): Promise<WikiCompileSettings | undefined> {
  const aid = props.artifactId
  const batchId = status.value?.batch_id
  loadingSettings.value = true
  try {
    const settings = await api.wikiCompileSettings(aid)
    if (aid !== props.artifactId || batchId !== status.value?.batch_id) return
    const config = status.value?.compile_config_snapshot
    if (mode !== 'start' && config) {
      return { ...settings, config }
    }
    return settings
  } catch (error) { await actionFailed(t('artifacts.compile.loadSettingsFailed'), error) } finally {
    loadingSettings.value = false
  }
}

async function openSettings(mode: SettingsMode): Promise<void> {
  const settings = await loadSettings(mode)
  if (!settings) return
  settingsMode.value = mode
  settingsView.value = settings
}

async function generateDirectory(action: DirectoryAction): Promise<void> {
  const settings = await loadSettings(action)
  if (!settings || directoryAction.value !== action) return
  await advance(action, {
    config: settings.config, schema_token: settings.schema_token,
    directory_instruction: settings.directory_instruction,
  })
}

async function submitSettings(config: WikiCompileConfig, directoryInstruction?: string): Promise<void> {
  const mode = settingsMode.value
  const settings = settingsView.value
  if (!mode || !settings) return
  const params = { config, schema_token: settings.schema_token }
  const ok = mode === 'start' ? await startCompile(params)
    : mode === 'rewrite' ? await rewritePages(params)
      : await advance(mode, { ...params, directory_instruction: directoryInstruction })
  if (ok) settingsView.value = null
}

async function rewritePages(options: Pick<WikiCompileStagePayload, 'config' | 'schema_token'>): Promise<boolean> {
  const current = status.value
  if (!current?.can_rewrite || advancing.value) return false
  const artifact = props.artifactId
  advancing.value = true
  try {
    const next = await api.rewriteWikiPages(artifact, current.batch_id, options)
    if (artifact !== props.artifactId) return false
    applyStatus({ ...next, compile_config_snapshot: options.config })
    emit('changed')
    return true
  } catch (error) {
    await actionFailed(t('artifacts.compile.rewriteStartFailed'), error)
    return false
  } finally {
    advancing.value = false
  }
}

async function advance(action: WikiCompileAction,
  options: Omit<WikiCompileStagePayload, 'batch_id' | 'toc_version'> = {}): Promise<boolean> {
  const aid = props.artifactId
  if (!status.value || advancing.value) return false
  advancing.value = true
  try {
    if (candidateEditor.value?.dirty && !await saveCandidate(candidateEditor.value.payload())) return false
    const current = status.value
    if (!current || aid !== props.artifactId) return false
    const next = await api.advanceWikiCompile(aid, action, {
      batch_id: current.batch_id, toc_version: current.toc_version, ...options,
    })
    if (aid !== props.artifactId) return false
    applyStatus({ batch_id: next.batch_id, state: next.state })
    emit('changed')
    await fetchStatus()
    return true
  } catch (error) {
    await actionFailed(t('artifacts.compile.advanceFailed'), error)
    return false
  } finally {
    advancing.value = false
  }
}

async function restoreCandidate(): Promise<void> {
  const aid = props.artifactId
  loadingSettings.value = true
  try {
    const settings = await api.wikiCompileSettings(aid)
    if (aid === props.artifactId) await advance('restore-toc', { schema_token: settings.schema_token })
  } catch (error) { await actionFailed(t('artifacts.compile.loadSettingsFailed'), error) } finally {
    loadingSettings.value = false
  }
}

async function confirmToc(toc: WikiTocSection[] | WikiTocTree<WikiCandidateLeaf>): Promise<void> {
  const current = status.value
  const artifactId = props.artifactId
  if (!Array.isArray(toc) && !current?.toc_version) return
  confirming.value = true
  try {
    const payload = Array.isArray(toc) ? toc : { toc, batch_id: current!.batch_id, toc_version: current!.toc_version! }
    const res = await api.confirmToc(artifactId, payload, props.expectedUpdatedAt)
    if (props.artifactId === artifactId && status.value?.batch_id === current?.batch_id) {
      applyStatus({ ...(current ?? { batch_id: '' }), state: res.state })
    }
  } catch (error) {
    if (props.artifactId === artifactId && status.value?.batch_id === current?.batch_id) {
      const issue = errorDetail(error)?.diagnostics?.find(issue => issue.code === 'wiki_toc_target_required')
      if (issue?.node_id) candidateEditor.value?.revealTarget(issue.node_id)
      await actionFailed(t('artifacts.compile.confirmTocFailed'), error)
    }
  } finally {
    confirming.value = false
  }
}

async function applyRebuild(): Promise<void> {
  const aid = props.artifactId
  const batchId = status.value?.batch_id
  if (!batchId || workflowBusy.value) return
  applyingRebuild.value = true
  try {
    const res = await api.applyWikiRebuild(aid, batchId)
    if (aid !== props.artifactId || batchId !== status.value?.batch_id) return
    applyStatus({ ...status.value, state: res.state })
    await fetchStatus()
  } catch (error) {
    if (aid === props.artifactId) await actionFailed(t('artifacts.compile.applyRebuildFailed'), error)
  } finally {
    applyingRebuild.value = false
  }
}

async function cancelCompile(): Promise<void> {
  cancelling.value = true
  try {
    const res = status.value?.compile_config_snapshot
      ? await api.cancelCompile(props.artifactId, props.expectedUpdatedAt, status.value.batch_id)
      : await api.cancelCompile(props.artifactId, props.expectedUpdatedAt)
    applyStatus({ ...(status.value ?? { batch_id: '' }), state: res.state })
    if (status.value?.compile_config_snapshot) await fetchStatus()
  } catch (error) { await actionFailed(t('artifacts.compile.cancelFailed'), error) } finally {
    cancelling.value = false
  }
}

/** 写操作统一错误面：409 stale_artifact → 提示 + emit changed（父级
 * reload 刷新乐观锁令牌）；其余走 detail 文案（409/422 信封）。 */
async function actionFailed(where: string, error: unknown): Promise<void> {
  if (errorCode(error) === 'stale_artifact') {
    ElMessage.error(t('artifacts.compile.staleRefreshed'))
    emit('changed')
  } else {
    ElMessage.error(`${where}：${await apiErrorDetail(error)}`)
  }
}

function errorDetail(error: unknown): { code?: string; diagnostics?: WikiDiagnostic[] } | undefined {
  return (error as { response?: { data?: { detail?: { code?: string; diagnostics?: WikiDiagnostic[] } } } })
    ?.response?.data?.detail
}

function errorCode(error: unknown): string | undefined {
  return errorDetail(error)?.code
}
</script>

<style scoped>
.wiki-compile { display: flex; flex-direction: column; gap: 14px; }
.wiki-compile__review { display: grid; gap: 10px; }
.wiki-compile__review-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.wiki-compile__review-head > span { font-size: 12px; color: var(--kb-text-secondary); }
/* 区块=hairline 卡（与 Wiki 阅读壳卡同一节奏）；标题走详情页 sec-head 语言
   （2026-11-13 用户两轮反馈「字又小」——11px 眉标弃用，13.5px 可读标题）。 */
.wiki-compile__sec {
  display: flex; flex-direction: column; gap: 10px;
  border: 1px solid var(--kb-border-light, #f1f5f9);
  border-radius: 10px;
  padding: 13px 16px 14px;
  background: var(--kb-bg-card, #fff);
}
.wiki-compile__sec-head {
  margin: 0; font-size: 13.5px; font-weight: 600;
  color: var(--kb-text-primary, inherit);
  display: flex; align-items: center; gap: 8px;
}
.wiki-compile__sec-head::before {
  content: ''; width: 3px; height: 13px; border-radius: 2px;
  background: var(--kb-accent, #0891b2); flex-shrink: 0;
}

.wiki-compile__directory { gap: 14px; }
.wiki-compile__directory-head, .wiki-compile__previous-directory {
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 10px 16px;
}
.wiki-compile__directory-heading { display: grid; gap: 4px; }
.wiki-compile__directory-summary {
  margin: 0; padding-inline-start: 11px; color: var(--kb-text-secondary); font-size: 12px;
}
.wiki-compile__directory-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.wiki-compile__directory-actions :deep(.el-button) { margin: 0; min-height: 28px; }
.wiki-compile__directory-actions :deep(.wiki-compile__directory-regenerate:not(.is-disabled)) {
  --el-button-text-color: var(--kb-accent-dark, #0e7490);
  --el-button-bg-color: var(--kb-accent-soft);
  --el-button-border-color: var(--kb-accent-medium);
  --el-button-hover-text-color: var(--kb-accent-dark, #0e7490);
  --el-button-hover-bg-color: var(--kb-accent-medium);
  --el-button-hover-border-color: var(--kb-accent);
}
.wiki-compile__previous-directory {
  padding: 8px 10px; border: 1px solid var(--kb-border); border-radius: 7px;
  background: var(--kb-bg-card-hover); color: var(--kb-text-secondary); font-size: 12px;
}
.wiki-compile__previous-directory summary { cursor: pointer; padding: 3px 0; }

/* ── 六步流程条：连接线 + 状态点 ── */
.wiki-compile__flow { gap: 12px; }
.wiki-compile__steps { display: flex; align-items: center; gap: 0; flex-wrap: wrap; }
.wiki-compile__step {
  display: inline-flex; align-items: center; gap: 7px; min-width: 0;
  color: var(--kb-text-tertiary, #94a3b8); font-size: 12.5px;
}
.wiki-compile__step + .wiki-compile__step { margin-left: 26px; position: relative; }
.wiki-compile__step + .wiki-compile__step::before {
  content: ''; position: absolute; left: -19px; top: 50%;
  width: 12px; height: 1px; background: var(--kb-border, #e2e8f0);
}
.wiki-compile__step-dot {
  display: inline-flex; align-items: center; justify-content: center; flex: 0 0 22px;
  height: 22px; border: 1px solid var(--kb-border, #e2e8f0); border-radius: 50%;
  font-size: 11px; font-weight: 600;
  transition: all .18s var(--kb-ease, ease);
}
.wiki-compile__step.is-done { color: var(--kb-accent, #0891b2); }
.wiki-compile__step.is-done .wiki-compile__step-dot {
  border-color: var(--kb-accent, #0891b2); background: var(--kb-accent, #0891b2); color: #fff;
}
.wiki-compile__step.is-current { color: var(--kb-accent, #0891b2); font-weight: 600; }
.wiki-compile__step.is-current .wiki-compile__step-dot {
  color: var(--kb-accent, #0891b2); background: var(--kb-accent-soft, rgba(8, 145, 178, 0.08));
  border-color: var(--kb-accent, #0891b2);
  box-shadow: 0 0 0 4px var(--kb-accent-soft, rgba(8, 145, 178, 0.08));
}
.wiki-compile__step.is-stopped { color: var(--kb-warning, #f59e0b); font-weight: 600; }
.wiki-compile__step.is-stopped .wiki-compile__step-dot {
  border-color: var(--kb-warning, #f59e0b); color: var(--kb-warning, #f59e0b);
}
.wiki-compile__flow-detail {
  margin: 0; padding-top: 9px; border-top: 1px solid var(--kb-border-light, #f1f5f9);
  color: var(--kb-text-secondary, #64748b); font-size: 12.5px;
}
@media (max-width: 1100px) { .wiki-compile__steps { gap: 8px; } .wiki-compile__step + .wiki-compile__step { margin-left: 0; } .wiki-compile__step + .wiki-compile__step::before { display: none; } }

/* ── 来源绑定 ── */
.wiki-compile__sources { display: flex; flex-direction: column; gap: 6px; }
.wiki-compile__src {
  display: flex; align-items: center; gap: 10px; padding: 8px 12px;
  border: 1px solid var(--kb-border, #e2e8f0); border-radius: 8px;
  background: var(--kb-bg-card, #fff);
  transition: border-color .14s var(--kb-ease, ease), box-shadow .14s var(--kb-ease, ease);
}
.wiki-compile__src:hover {
  border-color: var(--kb-accent-medium, rgba(8, 145, 178, 0.15));
  box-shadow: var(--kb-shadow-xs, 0 1px 2px rgba(0, 0, 0, 0.04));
}
.wiki-compile__src-main { flex: 1; min-width: 0; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.wiki-compile__src-title { font-size: 13px; font-weight: 600; color: var(--kb-text-primary, inherit); display: inline-flex; align-items: center; gap: 4px; }
.wiki-compile__dirs { display: inline-flex; gap: 4px; flex-wrap: wrap; }
.wiki-compile__empty { margin: 0; padding: 10px 2px; font-size: 12.5px; color: var(--kb-text-tertiary); }
.wiki-compile__add { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
.wiki-compile__add-domain { width: 180px; }
.wiki-compile__add-kb { width: 260px; }
.wiki-compile__add-dirs { flex: 1; min-width: 240px; }

.wiki-compile__phase {
  display: flex; align-items: center; gap: 10px; font-size: 13.5px;
  padding: 10px 14px; border-radius: 8px;
  background: var(--kb-bg-card-hover, #f8fafc);
  border: 1px solid var(--kb-border-light, #f1f5f9);
}
.wiki-compile__phase .el-icon { color: var(--kb-accent, #0891b2); }
.wiki-compile__idle { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.wiki-compile__hint { font-size: 12.5px; color: var(--kb-text-tertiary); }
</style>
