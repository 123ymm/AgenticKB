<template>
  <div class="artifact-detail">
    <!-- Header：图标+标题、徽章成组（高保真 ar-title/ar-badges 排版）+ 生命周期操作 -->
    <div class="artifact-detail__header">
      <div class="artifact-detail__head-left">
        <!-- 标题一行式（2026-11-13 用户拍板）：返回箭头+图标+标题+状态章全同行；
             全局页头已有「知识制品」，返回入口只留箭头不重复字样。 -->
        <div class="artifact-detail__title-row">
          <router-link
            to="/artifacts"
            class="artifact-back"
            :aria-label="t('artifacts.detail.backToList')"
            :title="t('artifacts.detail.backToList')"
          >
            <el-icon><ArrowLeft /></el-icon>
          </router-link>
          <span v-if="artifact" class="artifact-detail__kindicon" :class="`is-${artifact.kind}`" aria-hidden="true">
            {{ artifact.kind === 'wiki' ? 'W' : 'T' }}
          </span>
          <h2 class="artifact-detail__title">{{ artifact?.title || t('common.loading') }}</h2>
          <div v-if="artifact" class="artifact-detail__badges">
            <el-tag size="small" :type="statusTagType(artifact.status)">
              {{ statusLabel(artifact.status) }}
            </el-tag>
            <el-tag size="small" effect="plain">
              {{ artifact.kind === 'wiki' ? t('artifacts.detail.kindWiki') : t('artifacts.detail.kindTable') }}
            </el-tag>
            <!-- D01（66号 §5）：服务版本 tag——rev>0 且非停用时点明「rN 正在服务」。 -->
            <el-tag v-if="servingRevisionLabel" size="small" type="success" effect="plain">
              {{ servingRevisionLabel }}
            </el-tag>
            <!-- 草稿 tag 与 servingRevisionLabel 同源（Task 3.3 审查 Minor）：有
                 服务版（非停用且 rev>0）才说「另有待发布内容」；停用/rev0 语境一律
                 「draft 开放中」。 -->
            <el-tag v-if="artifact.draft_open" size="small" type="warning" effect="plain">
              {{ servingRevisionLabel ? t('artifacts.detail.pendingDraft') : t('artifacts.detail.draftOpen') }}
            </el-tag>
            <el-tag size="small" :type="artifact.visibility === 'public' ? 'success' : 'info'">
              {{ artifact.visibility === 'public' ? t('artifacts.detail.public') : t('artifacts.detail.private') }}
            </el-tag>
          </div>
        </div>
      </div>
      <div v-if="artifact && canWrite" class="artifact-detail__actions">
        <el-tooltip
          :content="wikiCompileActive ? t('artifacts.publish.compileInProgress') : t('artifacts.publish.noPending')"
          :disabled="hasPendingChanges && !wikiCompileActive"
          placement="bottom"
        >
          <span>
            <el-button
              type="primary"
              data-test="open-publish"
              :disabled="!hasPendingChanges || wikiCompileActive"
              @click="publishVisible = true"
            >{{ t('artifacts.detail.publish') }}</el-button>
          </span>
        </el-tooltip>
        <el-button v-if="artifact.status !== 'deprecated'" @click="deprecateArtifact">{{ t('artifacts.detail.deprecate') }}</el-button>
        <el-button v-if="artifact.status === 'deprecated'" @click="republishArtifact">{{ t('artifacts.detail.republish') }}</el-button>
        <el-button v-if="artifact.draft_open" type="warning" plain @click="discardDraftAction">{{ t('artifacts.detail.discardDraft') }}</el-button>
        <!-- 008 删除门禁：owner 且已停用才可删（级联硬删不可恢复）；未停用时置灰指路 -->
        <el-tooltip
          :content="artifact.status === 'deprecated'
            ? t('artifacts.detail.deleteHardTooltip')
            : t('artifacts.detail.deleteNeedsDeprecate')"
          placement="bottom"
        >
          <span>
            <el-button
              v-if="isOwner"
              type="danger"
              plain
              :disabled="artifact.status !== 'deprecated'"
              data-test="delete-artifact"
              @click="deleteArtifact"
            >{{ t('common.delete') }}</el-button>
          </span>
        </el-tooltip>
      </div>
    </div>

    <p v-if="artifact?.description" class="artifact-detail__desc">{{ artifact.description }}</p>

    <!-- Not found / no access -->
    <div v-if="!loading && loadError" class="artifact-detail__missing">
      <EmptyState :text="loadError" />
      <el-button type="primary" @click="reload">{{ t('common.retry') }}</el-button>
    </div>
    <div v-else-if="!loading && !artifact" class="artifact-detail__missing">
      <EmptyState :text="t('artifacts.detail.notFound')" />
      <router-link to="/artifacts">
        <el-button type="primary">{{ t('artifacts.detail.backToListShort') }}</el-button>
      </router-link>
    </div>

    <el-tabs v-if="artifact" v-model="activeTab" class="artifact-detail__tabs">
      <!-- ── 设计态：导入向导 / 列定义 / 行编辑三面板（owner+editor；viewer 无设计态）── -->
      <el-tab-pane name="design">
        <template #label><el-icon class="artifact-detail__tab-icon"><EditPen /></el-icon>{{ t('artifacts.detail.tabDesign') }}</template>
        <!-- L01 空制品引导（66号 §4）：刚创建的空制品给「下一步做什么」指路
             ——空 Wiki 提示从知识库生成；空表格提示上传 Excel 或编辑字段。 -->
        <el-alert
          v-if="emptyGuide"
          type="info"
          :closable="false"
          class="artifact-detail__empty-guide"
          data-test="design-empty-guide"
          :title="emptyGuide.title"
          :description="emptyGuide.description"
        />
        <!-- wiki 分支（2026-11-13 重构）：编译面板在上；内容区=统一三栏视图
             （目录｜正文默认渲染｜近邻图谱）——「页面｜图谱」切换取消，
             近邻并入右栏；canWrite 开写入口（编辑正文/页面属性/新建/删除/目录拖拽）。 -->
        <template v-if="artifact.kind === 'wiki'">
          <WikiCompilePanel
            :artifact-id="artifactId"
            :can-write="canWrite"
            :expected-updated-at="artifact.updated_at"
            @changed="reloadAll"
            @state-changed="wikiCompileState = $event"
          >
            <template #page-types>
              <WikiSchemaPanel v-if="canWrite" :artifact-id="artifactId" :artifact-updated-at="artifact.updated_at"
                :compile-state="wikiCompileState" @changed="reloadAll" />
            </template>
            <template #result>
              <WikiReaderPanel
                ref="wikiDraftReader"
                :key="artifactId"
                :artifact-id="artifactId"
                :can-write="canWrite"
                :expected-updated-at="artifact.updated_at"
                @changed="reload"
              />
            </template>
          </WikiCompilePanel>
        </template>
        <template v-else-if="canWrite">
          <ArtifactImportWizard
            :artifact-id="artifactId"
            :active="activeTab === 'design'"
            @imported="reloadAll"
          />
          <div class="artifact-detail__sec-head">
            <span class="artifact-detail__sec-title">{{ t('artifacts.detail.columnDefs') }}</span>
            <span class="artifact-detail__sec-sub">{{ t('artifacts.detail.columnDefsSub', { n: artifact.schema.length }) }}</span>
          </div>
          <ArtifactSchemaPanel
            :artifact-id="artifactId"
            :can-write="canWrite"
            :columns="artifact.schema"
            :expected-updated-at="artifact.updated_at"
            @changed="reloadAll"
          />
          <div class="artifact-detail__sec-head">
            <span class="artifact-detail__sec-title">{{ t('artifacts.detail.dataEdit') }}</span>
            <span class="artifact-detail__sec-sub">{{ t('artifacts.detail.dataEditSub') }}</span>
          </div>
          <ArtifactRowsPanel
            ref="rowsPanel"
            :artifact-id="artifactId"
            :can-write="canWrite"
            :columns="artifact.schema"
            :expected-updated-at="artifact.updated_at"
            :draft-open="artifact.draft_open"
            @changed="reload"
          />
        </template>
        <EmptyState v-else :text="t('artifacts.detail.designNoAccess')" />
      </el-tab-pane>

      <!-- ── 运行态：说明卡子组件 + 只读行表格（本棒可用）── -->
      <el-tab-pane name="runtime" lazy>
        <template #label><el-icon class="artifact-detail__tab-icon"><Reading /></el-icon>{{ t('artifacts.detail.tabRuntime') }}</template>
        <div class="artifact-detail__meta-bar">
          <!-- C01：说明卡（描述/使用说明/版本/消费方式 + artifact_ref 复制 +
               Agent 三条件区）整体抽入子组件——本视图已被多任务触碰，控行数。 -->
          <ArtifactUsagePanel :artifact="artifact" class="artifact-detail__desc-card" />
          <el-button data-test="edit-meta" :icon="Edit" @click="openMetaEdit">{{ t('artifacts.detail.editMeta') }}</el-button>
        </div>

        <!-- wiki 运行态阅读器/图谱（63号批次2 + 66号 D03.1）：面板自加载
             current_revision 投影；「页面｜图谱」内容区切换（只读——图谱
             draft=false 读正式版）。表格制品走下方只读行表（互斥）。 -->
        <template v-if="artifact.kind === 'wiki'">
          <!-- Q01 检索状态条（66号批次5 Task 5.3）：说明卡下方、内容区切换
               上方——切片向量四计数（done/total 百分比），failed>0/投影缺失
               黄色警示 + 修复投影入口（editor+；修复=幂等重入投影不动正文）。 -->
          <div
            v-if="wikiStatus && wikiStatus.revision > 0"
            class="artifact-detail__search-status"
            :class="{ 'is-warning': wikiUnits.failed > 0 || wikiUnits.total === 0 }"
            data-test="wiki-search-status-bar"
          >
            <el-tag
              v-if="wikiUnits.failed > 0 || wikiUnits.total === 0"
              type="warning" size="small"
            >{{ t('artifacts.detail.searchAbnormal') }}</el-tag>
            <el-tag v-else-if="wikiUnits.pending > 0" size="small">{{ t('artifacts.detail.vectorProcessing') }}</el-tag>
            <el-tag v-else type="success" size="small">{{ t('artifacts.detail.searchReady') }}</el-tag>
            <span class="artifact-detail__search-status-text">{{ wikiStatusText }}</span>
            <el-button
              v-if="canWrite && (wikiUnits.failed > 0 || wikiUnits.total === 0)"
              size="small" type="warning" plain
              :loading="wikiRepairing"
              data-test="wiki-status-repair-btn"
              @click="repairProjection"
            >{{ t('artifacts.detail.repairProjection') }}</el-button>
          </div>
          <WikiReaderPanel
            :key="`runtime-${artifactId}-${artifact.current_revision}`"
            :artifact-id="artifactId"
          />
        </template>
        <template v-else>
          <!-- 统一表格视图（与设计态同形态，只读）：行键并入主键列展示口径 -->
          <div v-loading="rowsLoading" class="artifact-detail__runtime-table">
            <ArtifactTableView
              :columns="runtimeColumns"
              :rows="runtimeRows"
              :editable="false"
              :show-sources="false"
              :index-offset="(rowsPage - 1) * rowsPageSize"
              :footer-text="t('artifacts.detail.runtimeFooter', { rows: rowsTotal, cols: runtimeColumns.length })"
            >
              <template #empty>
                <EmptyState :text="t('artifacts.detail.noRuntimeData')" />
              </template>
            </ArtifactTableView>
          </div>
          <el-pagination
            class="artifact-detail__pager"
            layout="total, sizes, prev, pager, next"
            :total="rowsTotal"
            :page-size="rowsPageSize"
            :page-sizes="[20, 50, 100]"
            :pager-count="7"
            :current-page="rowsPage"
            @current-change="onRowsPageChange"
            @size-change="onRowsSizeChange"
          />
        </template>
      </el-tab-pane>

      <!-- ── 成员：成员管理仅 owner（后端 ROLE_OWNER_ONLY）── -->
      <el-tab-pane name="members" lazy>
        <template #label><el-icon class="artifact-detail__tab-icon"><User /></el-icon>{{ t('artifacts.detail.tabMembers') }}</template>
        <ArtifactMembersPanel
          :artifact-id="artifactId"
          :can-manage="isOwner"
          :visibility="artifact.visibility"
          @changed="reload"
        />
      </el-tab-pane>

      <!-- ── 版本：revisions 列表 + 回滚（面板内）── -->
      <el-tab-pane name="versions" lazy>
        <template #label><el-icon class="artifact-detail__tab-icon"><Timer /></el-icon>{{ t('artifacts.detail.tabVersions') }}</template>
        <ArtifactVersionsPanel
          :key="artifactId"
          ref="versionsPanel"
          :artifact-id="artifactId"
          :can-write="canWrite"
          :current-revision="artifact.current_revision"
          :expected-updated-at="artifact.updated_at"
          :kind="artifact.kind"
          @changed="reloadAll"
        />
      </el-tab-pane>
    </el-tabs>

    <!-- 编辑元信息（PATCH：title/description/usage_note[/visibility owner] + 乐观锁） -->
    <el-dialog v-model="metaVisible" :title="t('artifacts.detail.editMeta')" width="560px">
      <el-form label-width="80px">
        <el-form-item :label="t('artifacts.reader.title')">
          <el-input v-model="metaForm.title" maxlength="200" />
        </el-form-item>
        <el-form-item :label="t('common.description')">
          <el-input v-model="metaForm.description" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item :label="t('artifacts.publish.usageNote')">
          <el-input
            v-model="metaForm.usage_note"
            type="textarea"
            :rows="3"
            :placeholder="t('artifacts.detail.metaUsageNotePlaceholder')"
          />
        </el-form-item>
        <!-- 008：公开/私有是 owner 专属治理决策（后端 403 兜底，前端同时收敛入口） -->
        <el-form-item v-if="isOwner" :label="t('artifacts.detail.visibility')">
          <el-radio-group v-model="metaForm.visibility" data-test="meta-visibility">
            <el-radio value="private">{{ t('artifacts.detail.privateOption') }}</el-radio>
            <el-radio value="public">{{ t('artifacts.detail.publicOption') }}</el-radio>
          </el-radio-group>
          <div class="artifact-detail__visibility-hint">
            {{ t('artifacts.detail.visibilityHint') }}
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="metaVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="metaSaving" data-test="submit-meta" @click="saveMeta">{{ t('common.save') }}</el-button>
      </template>
    </el-dialog>

    <!-- 发布：diff 三段预览 + usage_note 门禁 + change_summary + 干净态禁发（Task 12） -->
    <ArtifactPublishDialog
      v-model="publishVisible"
      :artifact-id="artifactId"
      :expected-updated-at="artifact?.updated_at"
      :usage-note="artifact?.usage_note || ''"
      :draft-open="artifact?.draft_open"
      :current-revision="artifact?.current_revision ?? 0"
      :unit-label="artifact?.kind === 'wiki' ? t('artifacts.publish.unitPage') : t('artifacts.publish.unitRow')"
      :kind="artifact?.kind"
      @published="reloadAll"
      @changed="reload"
      @locate-wiki-issue="locateWikiIssue"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowLeft, Edit, EditPen, Reading, Timer, User } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useArtifactsApi } from '@/api/artifacts'
import { useDocumentTitle } from '@/composables/useDocumentTitle'
import { apiErrorDetail } from '@/api/proxyClient'
import { t } from '@/locales/t'
import EmptyState from '@/components/common/EmptyState.vue'
import ArtifactImportWizard from '@/components/artifacts/ArtifactImportWizard.vue'
import ArtifactUsagePanel from '@/components/artifacts/ArtifactUsagePanel.vue'
import ArtifactTableView from '@/components/artifacts/ArtifactTableView.vue'
import ArtifactSchemaPanel from '@/components/artifacts/ArtifactSchemaPanel.vue'
import ArtifactRowsPanel from '@/components/artifacts/ArtifactRowsPanel.vue'
import ArtifactMembersPanel from '@/components/artifacts/ArtifactMembersPanel.vue'
import ArtifactVersionsPanel from '@/components/artifacts/ArtifactVersionsPanel.vue'
import ArtifactPublishDialog from '@/components/artifacts/ArtifactPublishDialog.vue'
import WikiCompilePanel from '@/components/artifacts/WikiCompilePanel.vue'
import WikiReaderPanel from '@/components/artifacts/WikiReaderPanel.vue'
import WikiSchemaPanel from '@/components/artifacts/WikiSchemaPanel.vue'
import type {
  ArtifactColumn,
  ArtifactDetail,
  ArtifactKind,
  ArtifactRow,
  WikiDiagnostic,
  WikiStatus,
  WikiUnitsStatus,
} from '@/types/artifacts'

const props = defineProps<{ artifactId: string }>()

const api = useArtifactsApi()
const router = useRouter()

const artifact = ref<ArtifactDetail | null>(null)

// 浏览器标签：制品标题跟随（加载前回落「知识制品」）——站名后缀取挂载时
// document.title（brand 启动期已写入）；须在 artifact 声明后（immediate 求值）
useDocumentTitle(() => artifact.value?.title || t('nav.artifacts'))
const loading = ref(false)
const loadError = ref('')
const activeTab = ref<'design' | 'runtime' | 'members' | 'versions'>('design')
const wikiDraftReader = ref<InstanceType<typeof WikiReaderPanel> | null>(null)

async function locateWikiIssue(issue: WikiDiagnostic) {
  activeTab.value = 'design'
  await nextTick()
  await wikiDraftReader.value?.locateDiagnostic?.(issue)
}

// 运行态只读行（非 draft，服务端分页）+ 运行态列（发布定格快照，懒加载）
const runtimeRows = ref<ArtifactRow[]>([])
const runtimeColumns = ref<ArtifactColumn[]>([])
const rowsTotal = ref(0)
const rowsPage = ref(1)
const rowsPageSize = ref(20)
const rowsLoading = ref(false)
const runtimeLoaded = ref(false)

// 版本面板（发布后命令式刷新 revisions）+ 行面板（跨面板变更后刷新行）
const versionsPanel = ref<InstanceType<typeof ArtifactVersionsPanel> | null>(null)
const rowsPanel = ref<InstanceType<typeof ArtifactRowsPanel> | null>(null)

// 元信息编辑
const metaVisible = ref(false)
const metaSaving = ref(false)
const metaForm = ref({ title: '', description: '', usage_note: '', visibility: 'private' })

// 发布
const publishVisible = ref(false)

// ── Q01 wiki 检索状态条 + 投影修复（66号批次5 Task 5.3）──

const wikiStatus = ref<WikiStatus | null>(null)
const wikiCompileState = ref('')
const wikiCompileActive = computed(() => artifact.value?.kind === 'wiki' &&
  ['preparing', 'awaiting_clusters', 'generating_toc', 'awaiting_toc', 'writing', 'awaiting_rebuild_apply']
    .includes(wikiCompileState.value))
const wikiRepairing = ref(false)

const EMPTY_UNITS: WikiUnitsStatus = { total: 0, done: 0, failed: 0, pending: 0 }
const wikiUnits = computed<WikiUnitsStatus>(() => wikiStatus.value?.units ?? EMPTY_UNITS)

/** done/total 百分比（total=0 无意义——投影缺失走警示文案）。 */
const wikiStatusPercent = computed(() => {
  const u = wikiUnits.value
  return u.total > 0 ? Math.round((u.done / u.total) * 100) : 0
})

const wikiStatusText = computed(() => {
  const u = wikiUnits.value
  if (u.total === 0) {
    return t('artifacts.detail.projectionMissing')
  }
  if (u.failed > 0) {
    return t('artifacts.detail.vectorFailed', {
      done: u.done, total: u.total, pct: wikiStatusPercent.value, failed: u.failed,
    })
  }
  if (u.pending > 0) {
    return t('artifacts.detail.vectorPending', { done: u.done, total: u.total, pct: wikiStatusPercent.value })
  }
  return t('artifacts.detail.vectorReady', { done: u.done, total: u.total })
})

/** 状态条是增强信息：拉取失败静默隐藏（不扰运行态主内容）。 */
async function loadWikiStatus(): Promise<void> {
  try {
    wikiStatus.value = await api.getWikiStatus(props.artifactId)
  } catch {
    wikiStatus.value = null
  }
}

/** 修复投影（editor+）：幂等重入——健康 no-op 后端自答；完成后刷新状态条。 */
async function repairProjection(): Promise<void> {
  wikiRepairing.value = true
  try {
    const result = await api.reprojectWiki(props.artifactId)
    ElMessage.success(result.reprojected ? t('artifacts.detail.repaired') : t('artifacts.detail.projectionHealthy'))
    await loadWikiStatus()
  } catch (error) {
    ElMessage.error(`${t('artifacts.detail.repairFailed')}：${await apiErrorDetail(error)}`)
  } finally {
    wikiRepairing.value = false
  }
}

// 制品（重新）加载后：wiki 已发布 → 拉检索状态；否则隐藏（rev0 无投影语义）
watch(() => artifact.value, (a) => {
  if (a?.kind === 'wiki' && a.current_revision > 0) void loadWikiStatus()
  else wikiStatus.value = null
})

/** canWrite = my_role ∈ {owner, editor}（详情响应附带；admin 后端归一 owner）。 */
const canWrite = computed(() => artifact.value?.my_role === 'owner' || artifact.value?.my_role === 'editor')
/** 成员管理仅 owner（后端 ROLE_OWNER_ONLY）。 */
const isOwner = computed(() => artifact.value?.my_role === 'owner')
/** 干净态 = draft 关闭且已有发布版 → 无待发布变更（后端 409 门禁镜像）。 */
const hasPendingChanges = computed(() =>
  !!artifact.value && (artifact.value.draft_open || artifact.value.current_revision === 0))
/** D01（66号 §5）：服务版本表述——有发布版且未停用时点明「rN 正在服务」；
 *  停用后 Agent 侧不可见，不再宣称「正在服务」（rev0 无发布版，返回 null）。 */
const servingRevisionLabel = computed(() => {
  const a = artifact.value
  if (!a || a.current_revision === 0 || a.status === 'deprecated') return null
  return t('artifacts.detail.serving', { rev: a.current_revision })
})

// ── L01 空制品引导（66号 §4）──────────────────────────────────────────

/** 引导文案（Record 键钉死 ArtifactKind 全集——四形态路线下新增 kind 时
 *  TS 强制补齐文案，与列表 KIND_CREATE_HINTS 同风格）。 */
const EMPTY_GUIDES = computed<Record<ArtifactKind, { title: string; description: string }>>(() => ({
  wiki: {
    title: t('artifacts.detail.emptyWikiTitle'),
    description: t('artifacts.detail.emptyWikiDesc'),
  },
  table: {
    title: t('artifacts.detail.emptyTableTitle'),
    description: t('artifacts.detail.emptyTableDesc'),
  },
}))

/** 空制品判定：从未发布（rev0）且无未发布改动（draft_open=false——导入/
 *  编译完成/建列/建页都会检出草稿，首次实质操作后引导自然消失）；表格
 *  再要求无列定义。viewer 无操作入口，不显示操作引导。 */
const emptyGuide = computed(() => {
  const a = artifact.value
  if (!a || !canWrite.value || a.current_revision > 0 || a.draft_open) return null
  if (a.kind !== 'wiki' && a.schema.length > 0) return null
  return EMPTY_GUIDES.value[a.kind]
})

async function reload() {
  loading.value = true
  loadError.value = ''
  try {
    artifact.value = await api.get(props.artifactId)
    // 008 UI：viewer（含公开读者）默认落在运行态——设计态对非写者只是空提示
    if (!loadingFirstTabDone.value && !canWrite.value) activeTab.value = 'runtime'
    loadingFirstTabDone.value = true
  } catch (error) {
    artifact.value = null
    loadError.value = `${t('common.loadFailed')}：${await apiErrorDetail(error)}`
  } finally {
    loading.value = false
  }
}

const loadingFirstTabDone = ref(false)

/**
 * 统一刷新（codex二审功能项②）：详情（乐观锁令牌+设计态 schema）+ 运行态
 * schema/行数据 + 行编辑面板 + 版本面板。导入/列变更/回滚/discard/发布/
 * 停用/恢复后一律走这里——原先分散的局部刷新是「回滚后部分缓存不刷新」的根因。
 */
async function reloadAll() {
  await reload()
  if (artifact.value?.kind === 'wiki') await wikiDraftReader.value?.reload?.()
  if (runtimeLoaded.value) {
    await Promise.all([loadRuntimeSchema(), loadRuntimeRows()])
  }
  rowsPanel.value?.loadRows?.()
  versionsPanel.value?.loadRevisions?.()
}

/**
 * 运行态列 = 发布定格快照（GET /table/columns?runtime=true 读
 * revisions.schema_json）——设计态草稿新列不再漏进运行态表头（空列）。
 */
async function loadRuntimeSchema() {
  try {
    runtimeColumns.value = await api.listColumns(
      props.artifactId, { runtime: true })
  } catch (error) {
    runtimeColumns.value = []
    ElMessage.error(`${t('artifacts.detail.loadRuntimeColsFailed')}：${await apiErrorDetail(error)}`)
  }
}

async function loadRuntimeRows() {
  rowsLoading.value = true
  try {
    const page = await api.listRows(props.artifactId, {
      page: rowsPage.value, size: rowsPageSize.value,
    })
    runtimeRows.value = page.rows
    rowsTotal.value = page.total
  } catch (error) {
    ElMessage.error(`${t('artifacts.detail.loadRuntimeRowsFailed')}：${await apiErrorDetail(error)}`)
  } finally {
    rowsLoading.value = false
  }
}

/** 运行态 tab 首次切入：schema + 行一起拉（懒加载；成员/版本面板走 lazy 自加载）。 */
function loadRuntimeData() {
  runtimeLoaded.value = true
  void Promise.all([loadRuntimeSchema(), loadRuntimeRows()])
}

watch(activeTab, (tab) => {
  // wiki 守卫保留：无表格运行态，不触发 table 列/行懒加载（阅读器面板自加载）
  if (tab === 'runtime' && !runtimeLoaded.value && artifact.value?.kind !== 'wiki') {
    loadRuntimeData()
  }
})

function onRowsPageChange(page: number) {
  rowsPage.value = page
  loadRuntimeRows()
}

/** 每页条数变更：回第一页重拉（与设计态行面板同口径）。 */
function onRowsSizeChange(size: number) {
  rowsPageSize.value = size
  rowsPage.value = 1
  loadRuntimeRows()
}

function openMetaEdit() {
  if (!artifact.value) return
  metaForm.value = {
    title: artifact.value.title,
    description: artifact.value.description || '',
    usage_note: artifact.value.usage_note || '',
    visibility: (artifact.value.visibility as string) || 'private',
  }
  metaVisible.value = true
}

async function saveMeta() {
  if (!artifact.value) return
  const title = metaForm.value.title.trim()
  if (!title) {
    ElMessage.warning(t('artifacts.detail.titleRequired'))
    return
  }
  metaSaving.value = true
  try {
    const updated = await api.updateMeta(props.artifactId, {
      title,
      description: metaForm.value.description.trim(),
      usage_note: metaForm.value.usage_note.trim(),
      // 后端对非 owner 改 visibility 一律 403——前端只在 owner 表单露出该字段
      ...(isOwner.value ? { visibility: metaForm.value.visibility } : {}),
      expected_updated_at: artifact.value.updated_at,
    })
    artifact.value = { ...artifact.value, ...updated }
    metaVisible.value = false
    ElMessage.success(t('artifacts.detail.metaSaved'))
  } catch (error) {
    ElMessage.error(`${t('artifacts.detail.saveFailed')}：${await apiErrorDetail(error)}`)
  } finally {
    metaSaving.value = false
  }
}

/** 删除（008 两级确认第二级）：仅已停用制品可删；输入标题确认后级联硬删。 */
async function deleteArtifact() {
  if (!artifact.value) return
  const title = artifact.value.title
  let typed: string
  try {
    const result = await ElMessageBox.prompt(
      t('artifacts.detail.deletePrompt', { title }),
      t('artifacts.detail.deleteTitle'),
      { type: 'warning', confirmButtonText: t('common.deletePermanently'), confirmButtonClass: 'el-button--danger' },
    )
    typed = String(result.value ?? '').trim()
  } catch {
    return
  }
  if (typed !== title) {
    ElMessage.warning(t('artifacts.detail.deleteMismatch'))
    return
  }
  try {
    await api.remove(props.artifactId)
    ElMessage.success(t('artifacts.detail.deleted'))
    await router.push('/artifacts')
  } catch (error) {
    const resp = (error as { response?: { status?: number; data?: { detail?: { code?: string } } } })?.response
    if (resp?.status === 409 && resp.data?.detail?.code === 'artifact_not_deprecated') {
      ElMessage.error(t('artifacts.detail.deleteNotDeprecated'))
      await reloadAll()
    } else {
      ElMessage.error(`${t('artifacts.detail.deleteFailed')}：${await apiErrorDetail(error)}`)
    }
  }
}

/** 简单生命周期动作（停用/恢复/丢弃）：确认 → POST → 统一刷新（reloadAll）。 */
async function lifecycleAction(fn: () => Promise<unknown>, confirmText: string) {
  try {
    await ElMessageBox.confirm(confirmText, { type: 'warning' })
  } catch {
    return
  }
  try {
    await fn()
    ElMessage.success(t('artifacts.detail.actionSuccess'))
    await reloadAll()
  } catch (error) {
    ElMessage.error(await apiErrorDetail(error))
  }
}

function deprecateArtifact() {
  if (!artifact.value) return
  void lifecycleAction(
    () => api.deprecate(props.artifactId, artifact.value?.updated_at),
    t('artifacts.detail.deprecateConfirm'),
  )
}

function republishArtifact() {
  if (!artifact.value) return
  void lifecycleAction(
    () => api.republish(props.artifactId, artifact.value?.updated_at),
    t('artifacts.detail.republishConfirm'),
  )
}

function discardDraftAction() {
  if (!artifact.value) return
  void lifecycleAction(
    () => api.discardDraft(props.artifactId, artifact.value?.updated_at),
    t('artifacts.detail.discardConfirm'),
  )
}

function statusTagType(status: string): 'info' | 'success' | 'danger' {
  if (status === 'published') return 'success'
  if (status === 'deprecated') return 'danger'
  return 'info'
}

function statusLabel(status: string): string {
  if (status === 'published') return t('artifacts.detail.statusPublished')
  if (status === 'deprecated') return t('artifacts.detail.statusDeprecated')
  return t('artifacts.detail.statusDraft')
}


onMounted(reload)

defineExpose({ reloadAll })
</script>

<style scoped>
.artifact-detail__tabs :deep(.el-tabs__item) { display: inline-flex; align-items: center; gap: 5px; }
.artifact-detail__tab-icon { font-size: 14px; }
.artifact-detail__header { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.artifact-detail__head-left { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; }
.artifact-back { display: inline-flex; align-items: center; gap: 4px; color: var(--kb-text-tertiary); text-decoration: none; font-size: 12px; flex-shrink: 0; }
.artifact-back:hover { color: var(--kb-accent, #0891b2); }
/* ── 标题行：返回箭头 + kindicon + 大标题 + 状态章 一行式（用户拍板：章不掉行） ── */
.artifact-detail__title-row {
  display: flex; align-items: center; gap: 10px; min-width: 0; flex-wrap: wrap;
}
.artifact-detail__kindicon {
  display: inline-grid; place-items: center; flex-shrink: 0;
  width: 34px; height: 34px; border-radius: 9px;
  border: 1px solid var(--kb-border, #e2e8f0);
  background: var(--kb-accent-soft, rgba(8, 145, 178, 0.08));
  color: var(--kb-accent, #0891b2);
  font-size: 14px; font-weight: 700;
}
.artifact-detail__title {
  margin: 0; font-size: 20px; font-weight: 600; letter-spacing: -.4px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  min-width: 0; flex-shrink: 1;
}
.artifact-detail__badges { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; flex-shrink: 0; }
.artifact-detail__desc { margin: 8px 0 12px; color: var(--kb-text-tertiary); font-size: 13px; }
.artifact-detail__missing { display: flex; flex-direction: column; align-items: center; gap: 12px; }
.artifact-detail__meta-bar { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 12px; }
/* 说明卡满宽（2026-11-13 用户反馈「框宽与页面不适配」——不再 720px 截断，
   与下方表格/阅读壳同宽对齐） */
.artifact-detail__desc-card { flex: 1; min-width: 0; }
.artifact-detail__visibility-hint { width: 100%; color: var(--kb-text-tertiary); font-size: 12px; line-height: 1.5; }
.artifact-detail__empty-guide { margin-bottom: 14px; }
/* Q01 检索状态条（66号批次5）：运行态 wiki 顶部一行；警示=黄边淡底 */
.artifact-detail__search-status {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  margin-bottom: 10px; padding: 6px 10px; border-radius: 6px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
}
.artifact-detail__search-status.is-warning {
  border-color: var(--el-color-warning-light-5, #f3d19e);
  background: var(--el-color-warning-light-9, #fdf6ec);
}
.artifact-detail__search-status-text { font-size: 12.5px; color: var(--kb-text-secondary, #606266); }
.artifact-detail__pager { margin-top: 12px; justify-content: flex-end; }
</style>

<style>
/**
 * 知识制品详情页 EP 组件观感统一层（非 scoped——作用于本页子树的所有
 * Element Plus 组件：行/字段/成员/版本/说明卡/导入向导/发布弹窗）。
 * 设计语言=docs/高保真 artifacts-1115：软表头、发丝线、soft 徽章、
 * 圆角弹窗。只调观感，不动组件行为（分页/展开/校验全保留）。
 */
.artifact-detail .el-table th.el-table__cell {
  background: var(--kb-bg-card-hover, #f8fafc);
  color: var(--kb-text-secondary, #64748b);
  font-weight: 500;
  font-size: 12px;
}
.artifact-detail .el-table td.el-table__cell { font-size: 12.5px; }
.artifact-detail .el-tag {
  border-radius: 4px;
  font-size: 11px;
  font-weight: 500;
}
.artifact-detail .el-tag--plain { background: transparent; }
/* 弹窗观感已由全局层统一（styles/global.css），页内不再重复覆盖 */
/* 页签规格（高保真 ar-tabs 观感）：可读字号 + 高命中区 + 2px 圆头活动条 */
.artifact-detail .el-tabs__item {
  font-size: 13.5px;
  height: 44px;
  line-height: 44px;
  font-weight: 500;
}
.artifact-detail .el-tabs__item.is-active { font-weight: 600; color: var(--kb-text-primary, #0f172a); }
.artifact-detail .el-tabs__active-bar { height: 2px; border-radius: 2px; }
.artifact-detail .el-descriptions__label {
  color: var(--kb-text-tertiary, #94a3b8);
  font-size: 12px;
  width: 92px;
}
.artifact-detail .el-descriptions__body { font-size: 12.5px; }
.artifact-detail__sec-head {
  display: flex; align-items: baseline; gap: 10px;
  margin: 22px 0 10px;
}
.artifact-detail__sec-head:first-child { margin-top: 4px; }
.artifact-detail__sec-title {
  display: inline-flex; align-items: center; gap: 8px;
  font-size: 14.5px; font-weight: 600;
  color: var(--kb-text-primary, inherit);
}
.artifact-detail__sec-title::before {
  content: '';
  width: 3px; height: 14px; border-radius: 2px;
  background: var(--kb-accent, #0891b2);
}
.artifact-detail__sec-sub { font-size: 12px; color: var(--kb-text-tertiary, #94a3b8); }
</style>
