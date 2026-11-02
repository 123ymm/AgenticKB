<template>
  <section class="workspace-shell" v-loading="loading">
    <header class="workspace-head">
      <el-button text class="back" @click="router.push({ name: 'workbench' })">
        <el-icon><ArrowLeft /></el-icon>返回工作台
      </el-button>
      <div class="workspace-title">
        <div class="title-row">
          <h2>{{ workspace?.title || '制品工作区' }}</h2>
          <el-tag v-if="workspace" size="small" :type="workspace.status === 'active' ? 'success' : 'info'">
            {{ workspace.status === 'active' ? '进行中' : '已归档' }}
          </el-tag>
        </div>
        <p>{{ workspace?.description || '接入资料，逐步加工，交付制品草稿。' }}</p>
      </div>
      <div class="workspace-actions">
        <span class="saved">✓ 制作方法已自动保存</span>
        <el-button disabled>运行工作区</el-button>
        <el-button type="primary" disabled>导出制品草稿</el-button>
      </div>
    </header>

    <div class="workspace-toolbar">
      <div class="view-switch">
        <button class="active">流程画布</button>
        <button>内容视图</button>
      </div>
      <span>当前批次 1 · {{ tables.length }} 个输入节点</span>
      <el-button text :loading="loadingTables" @click="loadTables"><el-icon><Refresh /></el-icon>刷新</el-button>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" />

    <div class="workspace-grid">
      <aside class="source-panel">
        <div class="panel-label"><span>输入来源</span><span>{{ tables.length }}</span></div>
        <button
          v-for="table in tables"
          :key="table.table_id"
          class="source-item"
          :class="{ selected: selectedId === table.table_id }"
          @click="selectTable(table.table_id)"
        >
          <el-icon><Grid /></el-icon>
          <span><b>{{ table.title }}</b><small>{{ table.row_count }} 条 · {{ table.sheet_name }}</small></span>
        </button>
        <button class="add-source" :disabled="workspace?.status !== 'active'" @click="openSourceDialog">
          <el-icon><Plus /></el-icon>接入资料
        </button>

        <div class="panel-divider" />
        <div class="panel-label"><span>加工结果</span><span>0</span></div>
        <p class="side-empty">接入资料后，可继续添加清洗、关联和抽取节点。</p>
      </aside>

      <main class="workspace-main">
        <template v-if="selectedTable">
          <div class="canvas-top">
            <span>输入节点</span><b>{{ selectedTable.title }}</b>
              <span class="spacer" />
            <el-tag size="small" effect="plain">{{ selectedTable.source_kind === 'kb' ? '知识库目录' : 'Excel' }}</el-tag>
          </div>
          <div class="canvas">
            <section class="source-node">
              <div class="node-icon"><el-icon><Document /></el-icon></div>
              <div><b>{{ selectedTable.title }}</b><small>{{ selectedTable.file_name }} / {{ selectedTable.sheet_name }}</small></div>
              <span class="node-count">{{ selectedTable.row_count }}</span>
            </section>
          </div>
          <section class="result-panel">
            <div class="result-head">
              <div><h3>{{ selectedTable.title }}</h3><p>{{ selectedTable.file_name }} / {{ selectedTable.sheet_name }}</p></div>
              <span>{{ rowResult.total }} 行</span>
            </div>
            <div class="table-wrap">
              <el-table :data="rowResult.items" size="small" max-height="390" empty-text="输入表没有数据行">
                <el-table-column prop="source_row" label="原行" width="70" />
                <el-table-column
                  v-for="column in selectedTable.schema_json"
                  :key="column.column_id"
                  :label="column.name"
                  min-width="130"
                  show-overflow-tooltip
                >
                  <template #default="{ row }">{{ displayCell(row.data[column.column_id]) }}</template>
                </el-table-column>
              </el-table>
            </div>
          </section>
        </template>
        <div v-else class="empty-canvas">
          <div class="empty-card">
            <el-icon><Files /></el-icon>
            <h3>把资料带进工作区</h3>
            <p>接入第一份资料，再添加加工动作。</p>
            <el-button type="primary" :disabled="workspace?.status !== 'active'" @click="openSourceDialog">
              <el-icon><Plus /></el-icon>接入资料
            </el-button>
          </div>
        </div>
      </main>

      <aside class="inspector">
        <template v-if="selectedTable">
          <div class="inspector-head"><span class="type-tag">输入来源</span><h3>{{ selectedTable.title }}</h3><p>{{ selectedTable.source_kind === 'kb' ? '知识库目录' : 'Excel / CSV' }}</p></div>
          <div class="inspector-tabs"><button class="active">配置</button><button>来源</button></div>
          <div class="inspector-body">
            <label>来源文件</label><div class="read-field">{{ selectedTable.file_name }}</div>
            <label>工作表</label><div class="read-field">{{ selectedTable.sheet_name }}</div>
            <label>表头行</label><div class="read-field">第 {{ selectedTable.header_row }} 行</div>
            <label>输出字段</label>
            <div class="schema-tags"><el-tag v-for="column in selectedTable.schema_json" :key="column.column_id" size="small" effect="plain">{{ column.name }} · {{ typeLabel(column.type) }}</el-tag></div>
            <el-alert v-if="selectedTable.warnings_json?.length" type="warning" :closable="false" :title="warningText(selectedTable.warnings_json)" />
            <el-button class="remove" type="danger" plain :disabled="workspace?.status !== 'active'" @click="removeSelected">
              <el-icon><Delete /></el-icon>移除输入表
            </el-button>
          </div>
        </template>
        <div v-else class="inspector-empty">选择一个输入来源查看配置。</div>
      </aside>
    </div>

    <footer class="workspace-foot">工作区半成品仅供制作协作；导出后仍需在知识制品内确认发布。</footer>

    <el-dialog v-model="sourceVisible" title="接入输入资料" width="760px" :close-on-click-modal="false" @closed="resetImport">
      <div class="source-choices">
        <button
          v-for="kind in sourceKinds"
          :key="kind.id"
          class="source-choice"
          :class="{ selected: sourceKind === kind.id, disabled: !kind.enabled }"
          :disabled="!kind.enabled"
          @click="sourceKind = kind.id"
        >
          <span class="choice-title"><el-icon><component :is="kind.icon" /></el-icon>{{ kind.title }}<em v-if="!kind.enabled">后续接入</em></span>
          <small>{{ kind.sub }}</small>
        </button>
      </div>

      <div v-if="sourceKind === 'excel'" class="excel-form">
        <div class="step-head"><span>1</span><div><b>上传 Excel</b><small>支持 .xlsx、.xls，文件不超过 20MB；CSV 将在后续版本接入。</small></div></div>
        <el-upload accept=".xlsx,.xls" :show-file-list="false" :http-request="uploadRequest" drag class="upload-box">
          <el-icon class="upload-icon"><UploadFilled /></el-icon>
          <div>{{ upload ? '重新选择文件' : '拖放 Excel 到这里，或点击选择文件' }}</div>
          <template #tip><div v-if="upload" class="uploaded-file">已上传：{{ upload.file_name }}</div></template>
        </el-upload>

        <template v-if="upload">
          <div class="step-head"><span>2</span><div><b>选择工作表与表头</b><small>每个工作表形成一张独立输入表。</small></div></div>
          <div class="form-row">
            <el-select v-model="sheet" placeholder="选择工作表" @change="preview = null">
              <el-option v-for="name in upload.sheets_json" :key="name" :label="name" :value="name" />
            </el-select>
            <el-input-number v-model="headerRow" :min="1" :max="10000" controls-position="right" @change="preview = null" />
            <span class="row-help">表头所在行</span>
            <el-button :loading="previewing" :disabled="!sheet" @click="loadPreview">解析预览</el-button>
          </div>
        </template>

        <template v-if="preview">
          <div class="step-head"><span>3</span><div><b>预览并确认</b><small>共 {{ preview.row_count }} 行，以下显示前 {{ preview.rows.length }} 行。</small></div></div>
          <el-input v-model="sourceName" maxlength="100" placeholder="输入来源名称" class="source-name" />
          <el-alert v-if="preview.warnings.length" type="warning" :closable="false" :title="warningText(preview.warnings)" />
          <el-table :data="preview.rows" size="small" max-height="300" border>
            <el-table-column prop="source_row" label="原行" width="70" />
            <el-table-column v-for="column in preview.columns" :key="column.column_id" :label="`${column.name} · ${typeLabel(column.type)}`" min-width="130" show-overflow-tooltip>
              <template #default="{ row }">{{ displayCell(row.data[column.column_id]) }}</template>
            </el-table-column>
          </el-table>
        </template>
      </div>
      <div v-else-if="sourceKind === 'kb'" class="excel-form kb-form">
        <div class="step-head"><span>1</span><div><b>选择知识库</b><small>仅展示当前用户在工作区所属知识域可见的知识库。</small></div></div>
        <el-select v-model="selectedKbId" class="wide-select" placeholder="选择知识库" :loading="kbLoading">
          <el-option v-for="kb in kbItems" :key="kb.id" :label="`${kb.name} · ${kb.document_count} 个文件`" :value="kb.id" />
        </el-select>

        <template v-if="selectedKbId">
          <div class="step-head"><span>2</span><div><b>选择目录和文件</b><small>可以按目录筛选，再勾选要带入工作区的文件。</small></div></div>
          <div class="kb-picker-row">
            <el-select v-model="selectedFolderId" class="folder-select" placeholder="全部目录" clearable>
              <el-option label="全部目录" value="" />
              <el-option v-for="folder in kbFolders" :key="folder.id" :label="folder.path" :value="folder.id" />
            </el-select>
            <el-input v-model="documentQuery" placeholder="按文件名筛选" clearable />
            <el-button :loading="kbLoading" @click="loadKbDocuments">刷新文件</el-button>
          </div>
          <div class="kb-doc-list" v-loading="kbLoading">
            <el-checkbox-group v-model="selectedDocumentIds">
              <el-checkbox v-for="doc in filteredKbDocuments" :key="doc.id" :value="doc.id" class="kb-doc-item">
                <span>{{ doc.document_name }}</span><small>{{ doc.directory_path || '根目录' }} · {{ doc.status || 'unknown' }}</small>
              </el-checkbox>
            </el-checkbox-group>
            <div v-if="!filteredKbDocuments.length" class="kb-empty">该目录暂无匹配文件</div>
          </div>
          <el-button type="primary" :loading="previewing" :disabled="!selectedDocumentIds.length" @click="loadKbPreview">预览选中文件</el-button>
        </template>

        <template v-if="preview && sourceKind === 'kb'">
          <div class="step-head"><span>3</span><div><b>预览并确认</b><small>已选 {{ selectedDocumentIds.length }} 个文件，共 {{ preview.row_count }} 行。</small></div></div>
          <el-input v-model="sourceName" maxlength="100" placeholder="输入输入表名称" class="source-name" />
          <el-table :data="preview.rows" size="small" max-height="300" border>
            <el-table-column v-for="column in preview.columns" :key="column.column_id" :label="column.name" min-width="130" show-overflow-tooltip>
              <template #default="{ row }">{{ displayCell(row.data[column.column_id]) }}</template>
            </el-table-column>
          </el-table>
        </template>
      </div>
      <el-alert v-if="dialogError" :title="dialogError" type="error" :closable="false" class="dialog-error" />
      <template #footer>
        <el-button @click="sourceVisible = false">取消</el-button>
        <el-button type="primary" :loading="confirming" :disabled="!preview || !sourceName.trim()" @click="confirmImport">接入资料</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, markRaw, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadRequestOptions } from 'element-plus'
import { ArrowLeft, Delete, Document, Files, FolderOpened, Grid, Link, Plus, Refresh, UploadFilled } from '@element-plus/icons-vue'
import { apiErrorDetail } from '@/api/proxyClient'
import {
  confirmWorkspaceExcel, confirmWorkspaceKb, getWorkspace, getWorkspaceTable, listWorkspaceKbDocuments,
  listWorkspaceKbFolders, listWorkspaceKbs, listWorkspaceTableRows, listWorkspaceTables,
  previewWorkspaceExcel, previewWorkspaceKb, removeWorkspaceTable, uploadWorkspaceExcel,
  type Workspace, type WorkspaceInputRow, type WorkspaceInputTable,
  type WorkspaceKbDocument, type WorkspaceKbFolder, type WorkspaceKbSummary,
  type WorkspacePreview, type WorkspaceUpload,
} from '@/api/workspaces'

const props = defineProps<{ workspaceId: string }>()
const router = useRouter()
const workspace = ref<Workspace>()
const tables = ref<WorkspaceInputTable[]>([])
const selectedId = ref('')
const selectedTable = ref<WorkspaceInputTable>()
const rowResult = ref<{ items: WorkspaceInputRow[]; total: number }>({ items: [], total: 0 })
const loading = ref(false), loadingTables = ref(false), error = ref('')
const sourceVisible = ref(false), sourceKind = ref('excel')
const upload = ref<WorkspaceUpload | null>(null), sheet = ref(''), headerRow = ref(1)
const preview = ref<WorkspacePreview | null>(null), sourceName = ref('')
const uploading = ref(false), previewing = ref(false), confirming = ref(false)
const dialogError = ref(''), idempotencyKey = ref('')
const kbItems = ref<WorkspaceKbSummary[]>([]), kbFolders = ref<WorkspaceKbFolder[]>([])
const kbDocuments = ref<WorkspaceKbDocument[]>([]), selectedKbId = ref(''), selectedFolderId = ref('')
const selectedDocumentIds = ref<string[]>([]), documentQuery = ref(''), kbLoading = ref(false)

const sourceKinds = [
  { id: 'kb', title: '知识库目录', sub: '导入文件和结构化正文，形成文档底表', icon: markRaw(FolderOpened), enabled: true },
  { id: 'excel', title: 'Excel / CSV', sub: '选择工作表，保留原始列与数据类型', icon: markRaw(Grid), enabled: true },
  { id: 'sql', title: 'SQL 数据表', sub: '读取指定连接的数据快照', icon: markRaw(Link), enabled: false },
  { id: 'recognized', title: '已识别的表格', sub: '选择知识库中已经解析的结构化表格', icon: markRaw(Grid), enabled: false },
  { id: 'artifact', title: '已有知识制品', sub: '引用有权限的正式版本快照', icon: markRaw(Files), enabled: false },
  { id: 'blank', title: '空白表', sub: '从字段和人工录入开始', icon: markRaw(Plus), enabled: false },
]

function newKey(): string {
  return globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

async function friendlyError(cause: unknown): Promise<string> {
  const detail = await apiErrorDetail(cause)
  const messages: Record<string, string> = {
    unsupported_file_type: '请选择 .xlsx 或 .xls 文件；CSV 暂未开放。',
    file_too_large: '文件超过 20MB，请拆分后重试。',
    invalid_excel: '文件不是有效的 Excel，或内容已经损坏。',
    excel_sheet_limits_exceeded: '工作表超过 1 万行、200 列或 50 万个单元格限制。',
    xlsx_archive_limits_exceeded: 'Excel 解压后过大或压缩比异常。',
    too_many_pending_uploads: '待确认上传过多，请先完成现有导入或稍后重试。',
    upload_expired: '上传已过期，请重新选择文件。',
    upload_object_missing: '原始上传文件已不存在，请重新选择文件。',
    object_store_timeout: '文件存储响应超时，请稍后重试。',
    storage_unavailable: '文件存储暂时不可用，请稍后重试。',
    workspace_archived: '工作区已归档，不能继续接入资料。',
    kb_not_visible: '知识库不可见或已不属于当前工作区知识域。',
    kb_folder_not_found: '知识库目录不存在，请刷新后重试。',
    kb_document_not_found: '所选文件已删除或不可见，请重新选择。',
    invalid_document_selection: '请选择至少一个文件，最多选择 500 个文件。',
  }
  return messages[detail] ?? detail
}

async function loadWorkspace(): Promise<void> {
  loading.value = true; error.value = ''
  try { workspace.value = await getWorkspace(props.workspaceId); await loadTables() }
  catch (cause) { error.value = await friendlyError(cause) }
  finally { loading.value = false }
}

async function loadTables(): Promise<void> {
  loadingTables.value = true
  try {
    tables.value = await listWorkspaceTables(props.workspaceId)
    if (selectedId.value && !tables.value.some(item => item.table_id === selectedId.value)) {
      selectedId.value = ''; selectedTable.value = undefined; rowResult.value = { items: [], total: 0 }
    }
  } catch (cause) { error.value = await friendlyError(cause) }
  finally { loadingTables.value = false }
}

async function selectTable(tableId: string): Promise<void> {
  selectedId.value = tableId; error.value = ''
  try {
    const [meta, rows] = await Promise.all([
      getWorkspaceTable(props.workspaceId, tableId),
      listWorkspaceTableRows(props.workspaceId, tableId),
    ])
    if (selectedId.value === tableId) { selectedTable.value = meta; rowResult.value = rows }
  } catch (cause) { error.value = await friendlyError(cause) }
}

function openSourceDialog(): void { resetImport(); sourceVisible.value = true }
function resetImport(): void {
  sourceKind.value = 'excel'; upload.value = null; sheet.value = ''; headerRow.value = 1
  preview.value = null; sourceName.value = ''; dialogError.value = ''; idempotencyKey.value = newKey()
  kbItems.value = []; kbFolders.value = []; kbDocuments.value = []; selectedKbId.value = ''
  selectedFolderId.value = ''; selectedDocumentIds.value = []; documentQuery.value = ''
}

async function uploadRequest(options: UploadRequestOptions): Promise<void> {
  const file = options.file as File
  uploading.value = true; dialogError.value = ''; preview.value = null
  try {
    upload.value = await uploadWorkspaceExcel(props.workspaceId, file)
    sheet.value = upload.value.sheets_json[0] ?? ''
    sourceName.value = file.name.replace(/\.(xlsx|xls)$/i, '')
    await loadPreview()
  } catch (cause) { dialogError.value = await friendlyError(cause); upload.value = null }
  finally { uploading.value = false }
}

async function loadPreview(): Promise<void> {
  if (!upload.value || !sheet.value) return
  previewing.value = true; dialogError.value = ''; preview.value = null
  try { preview.value = await previewWorkspaceExcel(props.workspaceId, upload.value.upload_id, sheet.value, headerRow.value) }
  catch (cause) { dialogError.value = await friendlyError(cause) }
  finally { previewing.value = false }
}

async function confirmImport(): Promise<void> {
  if (sourceKind.value === 'kb') { await confirmKbImport(); return }
  if (!upload.value || !preview.value || !sourceName.value.trim()) return
  confirming.value = true; dialogError.value = ''
  try {
    const table = await confirmWorkspaceExcel(props.workspaceId, upload.value.upload_id, {
      sheet: sheet.value, header_row: headerRow.value, title: sourceName.value.trim(),
      column_names: preview.value.columns.map(column => column.name), idempotency_key: idempotencyKey.value,
    })
    sourceVisible.value = false; await loadTables(); await selectTable(table.table_id)
    ElMessage.success(`已接入输入表“${table.title}”`)
  } catch (cause) { dialogError.value = await friendlyError(cause) }
  finally { confirming.value = false }
}

const filteredKbDocuments = computed(() => {
  const query = documentQuery.value.trim().toLowerCase()
  return query ? kbDocuments.value.filter(doc => doc.document_name.toLowerCase().includes(query)) : kbDocuments.value
})

async function loadKbCatalog(): Promise<void> {
  kbLoading.value = true; dialogError.value = ''
  try {
    kbItems.value = await listWorkspaceKbs(props.workspaceId)
    if (kbItems.value.length) selectedKbId.value = kbItems.value[0].id
  } catch (cause) { dialogError.value = await friendlyError(cause) }
  finally { kbLoading.value = false }
}

async function loadKbDocuments(): Promise<void> {
  if (!selectedKbId.value) return
  kbLoading.value = true; dialogError.value = ''; preview.value = null
  try {
    kbDocuments.value = await listWorkspaceKbDocuments(props.workspaceId, selectedKbId.value, selectedFolderId.value || undefined)
    selectedDocumentIds.value = selectedDocumentIds.value.filter(id => kbDocuments.value.some(doc => doc.id === id))
    sourceName.value = `${kbItems.value.find(item => item.id === selectedKbId.value)?.name || '知识库'}输入`
  } catch (cause) { dialogError.value = await friendlyError(cause) }
  finally { kbLoading.value = false }
}

async function loadKbPreview(): Promise<void> {
  if (!selectedKbId.value || !selectedDocumentIds.value.length) return
  previewing.value = true; dialogError.value = ''
  try { preview.value = await previewWorkspaceKb(props.workspaceId, selectedKbId.value, selectedDocumentIds.value) }
  catch (cause) { dialogError.value = await friendlyError(cause) }
  finally { previewing.value = false }
}

async function confirmKbImport(): Promise<void> {
  if (!preview.value || !selectedKbId.value || !selectedDocumentIds.value.length || !sourceName.value.trim()) return
  confirming.value = true; dialogError.value = ''
  try {
    const table = await confirmWorkspaceKb(props.workspaceId, {
      kb_id: selectedKbId.value, folder_id: selectedFolderId.value || null,
      document_ids: selectedDocumentIds.value, title: sourceName.value.trim(), idempotency_key: idempotencyKey.value,
    })
    sourceVisible.value = false; await loadTables(); await selectTable(table.table_id)
    ElMessage.success(`已接入输入表“${table.title}”`)
  } catch (cause) { dialogError.value = await friendlyError(cause) }
  finally { confirming.value = false }
}

watch(sourceKind, (kind) => { if (kind === 'kb' && sourceVisible.value && !kbItems.value.length) void loadKbCatalog() })
watch(selectedKbId, async (kbId) => {
  if (!kbId || sourceKind.value !== 'kb') return
  kbLoading.value = true; dialogError.value = ''; preview.value = null; selectedFolderId.value = ''
  try {
    kbFolders.value = await listWorkspaceKbFolders(props.workspaceId, kbId)
    await loadKbDocuments()
  } catch (cause) { dialogError.value = await friendlyError(cause); kbLoading.value = false }
})
watch(selectedFolderId, () => { if (sourceKind.value === 'kb' && selectedKbId.value) void loadKbDocuments() })

async function removeSelected(): Promise<void> {
  if (!selectedTable.value) return
  try { await ElMessageBox.confirm(`移除输入表“${selectedTable.value.title}”？`, '移除输入来源', { type: 'warning' }) }
  catch { return }
  try {
    await removeWorkspaceTable(props.workspaceId, selectedTable.value.table_id)
    selectedId.value = ''; selectedTable.value = undefined; rowResult.value = { items: [], total: 0 }
    await loadTables(); ElMessage.success('输入表已移除')
  } catch (cause) { error.value = await friendlyError(cause) }
}

function displayCell(value: unknown): string {
  if (value === null || value === undefined) return '—'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}
function typeLabel(type: string): string { return ({ text: '文本', number: '数值', bool: '布尔', date: '日期' } as Record<string, string>)[type] ?? type }
function warningText(warnings: string[]): string {
  const labels: Record<string, string> = { formula_cached_values: '公式按缓存值读取', formula_cache_missing: '部分公式没有缓存结果', merged_cells_not_filled: '合并单元格仅保留左上角', excel_error_cells: '错误单元格已置空', xls_cached_values: '旧版 Excel 按缓存值读取' }
  return warnings.map(code => labels[code] ?? code).join('；')
}

onMounted(loadWorkspace)
</script>

<style scoped>
.workspace-shell { min-height: 100%; color: var(--kb-text-primary); background: var(--kb-bg-card); }
.workspace-head { display: flex; align-items: center; gap: 20px; min-height: 92px; padding: 16px 22px; border-bottom: 1px solid var(--kb-border); }
.back { align-self: flex-start; margin-top: 4px; }.workspace-title { min-width: 0; flex: 1; }.title-row { display: flex; align-items: center; gap: 9px; }.title-row h2 { margin: 0; font-size: 20px; }.workspace-title p { margin: 6px 0 0; color: var(--kb-text-secondary); font-size: 12px; }.workspace-actions { display: flex; align-items: center; gap: 9px; }.saved { color: var(--el-color-success); font-size: 11px; }
.workspace-toolbar { display: flex; align-items: center; gap: 14px; min-height: 52px; padding: 9px 16px; border-bottom: 1px solid var(--kb-border); color: var(--kb-text-tertiary); font-size: 12px; }.workspace-toolbar > .el-button { margin-left: auto; }.view-switch { display: flex; gap: 3px; padding: 3px; border: 1px solid var(--kb-border); border-radius: 7px; background: var(--kb-bg-page); }.view-switch button { padding: 6px 11px; border: 0; border-radius: 5px; color: var(--kb-text-secondary); background: transparent; cursor: pointer; }.view-switch .active { color: var(--kb-accent); background: var(--kb-bg-card); box-shadow: 0 1px 3px rgba(15,23,42,.12); }
.workspace-grid { display: grid; grid-template-columns: 190px minmax(0, 1fr) 290px; min-height: 720px; }.source-panel { padding: 15px 10px; border-right: 1px solid var(--kb-border); background: var(--kb-bg-page); }.panel-label { display: flex; justify-content: space-between; padding: 0 7px 8px; color: var(--kb-text-tertiary); font-size: 11px; }.source-item { display: flex; width: 100%; gap: 8px; align-items: flex-start; padding: 9px 8px; border: 0; border-radius: 6px; color: var(--kb-text-primary); background: transparent; text-align: left; cursor: pointer; }.source-item:hover { background: var(--kb-bg-card); }.source-item.selected { color: var(--kb-accent); background: var(--kb-accent-soft); }.source-item b { display: block; max-width: 132px; overflow: hidden; font-size: 12px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }.source-item small { display: block; margin-top: 3px; color: var(--kb-text-tertiary); font-size: 10px; }.add-source { display: flex; align-items: center; gap: 6px; width: 100%; padding: 9px 7px; border: 0; color: var(--kb-accent); background: transparent; cursor: pointer; }.add-source:disabled { opacity: .45; cursor: not-allowed; }.panel-divider { margin: 17px 4px; border-top: 1px solid var(--kb-border); }.side-empty { padding: 2px 7px; color: var(--kb-text-tertiary); font-size: 11px; line-height: 1.7; }
.workspace-main { min-width: 0; }.canvas-top { display: flex; align-items: center; gap: 8px; min-height: 42px; padding: 8px 15px; border-bottom: 1px solid var(--kb-border); color: var(--kb-text-tertiary); font-size: 11px; }.canvas-top .spacer { flex: 1; }.canvas { position: relative; min-height: 230px; padding: 55px; background-color: var(--kb-bg-page); background-image: radial-gradient(var(--kb-border) .8px, transparent .8px); background-size: 16px 16px; }.source-node { display: flex; align-items: center; gap: 10px; width: min(360px, 75%); padding: 14px; border: 1px solid var(--kb-accent); border-radius: 9px; background: var(--kb-bg-card); box-shadow: 0 5px 16px rgba(15,23,42,.12); }.node-icon { display: grid; width: 34px; height: 34px; flex: none; place-items: center; border-radius: 7px; color: var(--kb-accent); background: var(--kb-accent-soft); }.source-node b,.source-node small { display: block; }.source-node small { margin-top: 4px; color: var(--kb-text-tertiary); font-size: 10px; }.node-count { margin-left: auto; color: var(--kb-text-secondary); }.result-panel { border-top: 1px solid var(--kb-border); }.result-head { display: flex; justify-content: space-between; align-items: flex-start; padding: 14px 16px; }.result-head h3 { margin: 0; font-size: 14px; }.result-head p { margin: 5px 0 0; color: var(--kb-text-tertiary); font-size: 11px; }.result-head > span { color: var(--kb-text-tertiary); font-size: 11px; }.table-wrap { overflow: hidden; border-top: 1px solid var(--kb-border); }.empty-canvas { display: grid; min-height: 720px; place-items: center; background-color: var(--kb-bg-page); background-image: radial-gradient(var(--kb-border) .8px, transparent .8px); background-size: 16px 16px; }.empty-card { padding: 42px; border: 1px solid var(--kb-border); border-radius: 12px; background: var(--kb-bg-card); text-align: center; box-shadow: 0 5px 20px rgba(15,23,42,.08); }.empty-card > .el-icon { color: var(--kb-accent); font-size: 32px; }.empty-card h3 { margin: 12px 0 6px; }.empty-card p { margin: 0 0 18px; color: var(--kb-text-tertiary); font-size: 12px; }
.inspector { min-width: 0; border-left: 1px solid var(--kb-border); }.inspector-head { padding: 17px 16px 13px; border-bottom: 1px solid var(--kb-border); }.type-tag { color: var(--kb-accent); font-size: 11px; }.inspector-head h3 { margin: 7px 0 4px; font-size: 14px; }.inspector-head p { margin: 0; color: var(--kb-text-tertiary); font-size: 11px; }.inspector-tabs { display: flex; gap: 18px; padding: 0 14px; border-bottom: 1px solid var(--kb-border); }.inspector-tabs button { padding: 11px 0; border: 0; border-bottom: 2px solid transparent; color: var(--kb-text-tertiary); background: transparent; }.inspector-tabs .active { color: var(--kb-accent); border-bottom-color: var(--kb-accent); }.inspector-body { padding: 16px; }.inspector-body label { display: block; margin: 15px 0 6px; font-size: 11px; font-weight: 600; }.inspector-body label:first-child { margin-top: 0; }.read-field { padding: 8px 9px; overflow: hidden; border: 1px solid var(--kb-border); border-radius: 5px; color: var(--kb-text-secondary); font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }.schema-tags { display: flex; gap: 5px; flex-wrap: wrap; }.inspector-body .el-alert { margin-top: 15px; }.remove { width: 100%; margin-top: 24px; }.inspector-empty { padding: 60px 20px; color: var(--kb-text-tertiary); font-size: 12px; text-align: center; }.workspace-foot { padding: 10px 16px; border-top: 1px solid var(--kb-border); color: var(--kb-text-tertiary); background: var(--kb-bg-page); font-size: 10px; }
.source-choices { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }.source-choice { display: block; padding: 14px; border: 1px solid var(--kb-border); border-radius: 8px; color: var(--kb-text-primary); background: var(--kb-bg-card); text-align: left; cursor: pointer; }.source-choice.selected { border-color: var(--kb-accent); background: var(--kb-accent-soft); }.source-choice.disabled { opacity: .52; cursor: not-allowed; }.choice-title { display: flex; align-items: center; gap: 7px; font-size: 13px; font-weight: 600; }.choice-title em { margin-left: auto; color: var(--kb-text-tertiary); font-size: 10px; font-style: normal; font-weight: 400; }.source-choice small { display: block; margin-top: 6px; color: var(--kb-text-tertiary); font-size: 11px; }.excel-form { margin-top: 18px; padding-top: 17px; border-top: 1px solid var(--kb-border); }.step-head { display: flex; align-items: flex-start; gap: 9px; margin: 16px 0 10px; }.step-head > span { display: grid; width: 23px; height: 23px; flex: none; place-items: center; border-radius: 50%; color: #fff; background: var(--kb-accent); font-size: 11px; }.step-head b,.step-head small { display: block; }.step-head small { margin-top: 3px; color: var(--kb-text-tertiary); font-size: 11px; }.upload-box :deep(.el-upload-dragger) { padding: 20px; }.upload-icon { color: var(--kb-accent); font-size: 28px; }.uploaded-file { margin-top: 7px; color: var(--el-color-success); text-align: center; }.form-row { display: flex; align-items: center; gap: 10px; }.form-row .el-select { width: 230px; }.row-help { color: var(--kb-text-tertiary); font-size: 11px; }.source-name { margin-bottom: 10px; }.dialog-error { margin-top: 14px; }.wide-select { width: 100%; }.kb-picker-row { display: flex; align-items: center; gap: 9px; margin-bottom: 10px; }.kb-picker-row .folder-select { width: 230px; }.kb-picker-row .el-input { max-width: 220px; }.kb-doc-list { max-height: 240px; margin-bottom: 12px; padding: 8px 10px; overflow-y: auto; border: 1px solid var(--kb-border); border-radius: 6px; }.kb-doc-item { display: flex; width: 100%; min-height: 34px; align-items: flex-start; margin: 0; padding: 6px 0; border-bottom: 1px dashed var(--kb-border-light); }.kb-doc-item:last-child { border-bottom: 0; }.kb-doc-item :deep(.el-checkbox__label) { display: flex; min-width: 0; flex: 1; flex-direction: column; gap: 2px; }.kb-doc-item small { overflow: hidden; color: var(--kb-text-tertiary); font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }.kb-empty { padding: 22px; color: var(--kb-text-tertiary); text-align: center; font-size: 12px; }
@media (max-width: 1150px) { .workspace-grid { grid-template-columns: 170px minmax(0,1fr); }.inspector { grid-column: 2; border-top: 1px solid var(--kb-border); border-left: 0; }.workspace-actions .saved { display: none; } }
@media (max-width: 760px) { .workspace-head { align-items: flex-start; flex-wrap: wrap; }.workspace-actions { width: 100%; }.workspace-grid { display: block; }.source-panel { border-right: 0; border-bottom: 1px solid var(--kb-border); }.source-choices { grid-template-columns: 1fr; }.form-row, .kb-picker-row { align-items: stretch; flex-direction: column; }.form-row .el-select, .kb-picker-row .folder-select, .kb-picker-row .el-input { width: 100%; max-width: none; } }
</style>
