<template>
  <div class="versions-panel">
    <el-table v-loading="loading" :data="revisions" size="small">
      <el-table-column :label="t('artifacts.publish.version')" width="90">
        <template #default="{ row }">
          r{{ row.revision }}
          <el-tag
            v-if="row.revision === currentRevision"
            size="small"
            type="success"
          >{{ t('artifacts.publish.currentTag') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="row_count" :label="countColumnLabel" width="90" align="right" />
      <el-table-column prop="change_summary" :label="t('artifacts.publish.changeSummary')" min-width="200" show-overflow-tooltip />
      <el-table-column :label="t('artifacts.publish.publisher')" width="140">
        <template #default="{ row }">{{ displayNameOf(row.published_by) }}</template>
      </el-table-column>
      <el-table-column :label="t('artifacts.publish.publishedAt')" width="170">
        <template #default="{ row }">{{ formatTime(row.published_at) }}</template>
      </el-table-column>
      <el-table-column v-if="canWrite" :label="t('common.actions')" :width="kind === 'wiki' ? 150 : 90" fixed="right">
        <template #default="{ row }">
          <el-button v-if="kind === 'wiki'" size="small" text type="primary"
            data-test="view-wiki-revision" @click="viewRevision = row.revision">{{ t('common.view') }}</el-button>
          <el-button
            v-if="row.revision !== currentRevision"
            size="small"
            text
            type="warning"
            data-test="rollback-btn"
            @click="rollbackTo(row)"
          >{{ t('artifacts.publish.rollback') }}</el-button>
        </template>
      </el-table-column>
      <template #empty>
        <EmptyState :text="t('artifacts.publish.noRevisions')" />
      </template>
    </el-table>
    <el-dialog v-if="viewRevision !== null" :model-value="true" :title="t('artifacts.publish.viewRevisionTitle', { rev: viewRevision })"
      width="min(1280px, 96vw)" append-to-body data-test="wiki-revision-dialog" @close="viewRevision = null">
      <details>
        <summary>{{ t('artifacts.publish.revisionPageTypes') }}</summary>
        <WikiSchemaPanel :key="viewRevision" :artifact-id="artifactId" :revision="viewRevision" />
      </details>
      <WikiReaderPanel :key="viewRevision" :artifact-id="artifactId" :revision="viewRevision" />
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useArtifactsApi } from '@/api/artifacts'
import { apiErrorDetail } from '@/api/proxyClient'
import { t } from '@/locales/t'
import EmptyState from '@/components/common/EmptyState.vue'
import WikiReaderPanel from './WikiReaderPanel.vue'
import WikiSchemaPanel from './WikiSchemaPanel.vue'
import type { ArtifactKind, RevisionInfo } from '@/types/artifacts'

const props = defineProps<{
  artifactId: string
  canWrite: boolean
  currentRevision: number
  /** 乐观锁令牌（artifact.updated_at）。 */
  expectedUpdatedAt?: string
  /** V01（66号）：计数列头按类型——wiki 的 revisions.row_count 由
   *  db_wiki.publish 写入发布页数，列头须「页数」；缺省 table=行数。 */
  kind?: ArtifactKind
}>()

const emit = defineEmits<{ changed: [] }>()

/** 计数列头：wiki→页数 / table（含缺省）→行数。 */
const countColumnLabel = computed(() => (props.kind === 'wiki' ? t('artifacts.publish.pagesCount') : t('artifacts.publish.rowsCount')))

const api = useArtifactsApi()

const revisions = ref<RevisionInfo[]>([])
const loading = ref(false)
const viewRevision = ref<number | null>(null)
/** 发布人目录（user_id → 显示名/登录名；2026-11-13 用户反馈「发布人一堆
 *  ID」）——成员行由后端 JOIN 回填名称；名单加载失败/查不到兜底原值。 */
const nameDirectory = ref(new Map<string, string>())

onMounted(() => {
  void loadRevisions()
  api.listMembers(props.artifactId)
    .then(members => {
      nameDirectory.value = new Map(members.map(m => [
        m.user_id, m.user_name || m.username || m.user_id,
      ]))
    })
    .catch(() => { /* 目录不可得（viewer 无成员读权限等）→ 兜底原值展示 */ })
})

function displayNameOf(publisher: string): string {
  return nameDirectory.value.get(publisher) ?? publisher
}

async function loadRevisions(): Promise<void> {
  loading.value = true
  try {
    revisions.value = await api.listRevisions(props.artifactId)
  } catch (error) {
    revisions.value = []
    ElMessage.error(`${t('artifacts.publish.loadFailed')}：${await apiErrorDetail(error)}`)
  } finally {
    loading.value = false
  }
}

/** 回滚 = 拨指针（数据不动）：current_revision 直接指回历史版，运行态立即生效。 */
async function rollbackTo(row: RevisionInfo): Promise<void> {
  try {
    await ElMessageBox.confirm(
      t('artifacts.publish.rollbackConfirm', { rev: row.revision }),
      t('artifacts.publish.rollbackTitle'), { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await api.rollback(props.artifactId, row.revision, props.expectedUpdatedAt)
    ElMessage.success(t('artifacts.publish.rolledBack', { rev: row.revision }))
    emit('changed')
    await loadRevisions()
  } catch (error) {
    const resp = (error as { response?: { status?: number; data?: { detail?: { code?: string } } } })?.response
    if (resp?.status === 409 && resp.data?.detail?.code === 'stale_artifact') {
      ElMessage.error(t('artifacts.publish.staleRefreshedRetry'))
      emit('changed')
    } else {
      ElMessage.error(await apiErrorDetail(error))
    }
  }
}

function formatTime(value: string | null): string {
  return value ? value.replace('T', ' ').slice(0, 19) : '—'
}

defineExpose({ rollbackTo, loadRevisions })
</script>

<style scoped>
.versions-panel { display: flex; flex-direction: column; gap: 10px; }
</style>
