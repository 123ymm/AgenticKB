<template>
  <section class="workbench">
    <div class="workbench__hero">
      <p class="workbench__eyebrow">知识制作</p>
      <h2>工作台</h2>
      <p>在工作区中组织资料、加工结果，并交付为知识制品草稿。</p>
    </div>

    <div class="toolbar">
      <el-input v-model="query" placeholder="搜索名称" clearable @change="reload" />
      <el-select v-model="status" @change="reload"><el-option label="进行中" value="active" /><el-option label="已归档" value="archived" /></el-select>
      <el-button :disabled="!domain.currentDomain" @click="open()">新建工作区</el-button>
      <el-button @click="load">刷新</el-button>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-table v-loading="loading" :data="items">
      <el-table-column prop="title" label="名称" />
      <el-table-column prop="description" label="用途" show-overflow-tooltip />
      <el-table-column label="操作" width="220"><template #default="{ row }">
        <el-button text type="primary" @click="enter(row)">打开工作区</el-button>
        <el-button text @click="open(row)">{{ row.status === 'active' ? '编辑' : '查看' }}</el-button>
        <el-button text :disabled="saving" @click="toggle(row)">{{ row.status === 'active' ? '归档' : '恢复' }}</el-button>
      </template></el-table-column>
    </el-table>
    <div class="toolbar"><el-button :disabled="page === 0 || loading" @click="page--; load()">上一页</el-button><span>第 {{ page + 1 }} 页</span><el-button :disabled="items.length < 50 || loading" @click="page++; load()">下一页</el-button></div>
    <el-dialog v-model="visible" title="工作区信息" width="520px" :close-on-click-modal="false">
      <el-form label-position="top">
        <el-form-item label="名称"><el-input v-model="title" maxlength="100" :disabled="editing?.status === 'archived'" /></el-form-item>
        <el-form-item label="用途说明"><el-input v-model="description" type="textarea" :rows="5" maxlength="4000" :disabled="editing?.status === 'archived'" /></el-form-item>
      </el-form>
      <el-alert v-if="dialogError" :title="dialogError" type="error" :closable="false" />
      <template #footer><el-button @click="visible = false">关闭</el-button><el-button v-if="editing?.status !== 'archived'" type="primary" :loading="saving" :disabled="!title.trim()" @click="save">保存</el-button></template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { createProxyClient } from '@/api/proxyClient'
import { useDomainStore } from '@/stores/domain'
interface Workspace { workspace_id: string; title: string; description: string; status: 'active' | 'archived'; version: number }
const client = createProxyClient('mining', { includeDomainQuery: false })
const domain = useDomainStore()
const router = useRouter()
const items = ref<Workspace[]>([]), editing = ref<Workspace>()
const query = ref(''), status = ref('active'), page = ref(0)
const loading = ref(false), saving = ref(false), visible = ref(false)
const error = ref(''), dialogError = ref(''), title = ref(''), description = ref('')
let generation = 0
// 每次加载递增请求序号，防止切域或切页后旧响应覆盖当前列表。
function message(e: any) { return e?.response?.status === 409 ? '工作区已变更，请关闭窗口并刷新后重新编辑。' : '操作失败，请检查权限或稍后重试。' }
async function load() {
  const token = ++generation
  items.value = []; error.value = ''
  if (!domain.currentDomain) { loading.value = false; return }
  loading.value = true
  try {
    const { data } = await client.get('/api/workspaces', { params: { domain_id: domain.currentDomain, status: status.value, q: query.value, offset: page.value * 50 } })
    if (token === generation) items.value = data.items
  } catch (e) { if (token === generation) error.value = message(e) }
  finally { if (token === generation) loading.value = false }
}
function reload() { page.value = 0; void load() }
function enter(row: Workspace) { void router.push({ name: 'workspace-detail', params: { workspaceId: row.workspace_id } }) }
function open(row?: Workspace) { editing.value = row; title.value = row?.title ?? ''; description.value = row?.description ?? ''; dialogError.value = ''; visible.value = true }
async function save() {
  // 编辑携带列表读取时的版本，后端据此拒绝过期修改；冲突时保留表单内容。
  if (saving.value || !title.value.trim()) return
  saving.value = true; dialogError.value = ''
  try {
    const body = { title: title.value.trim(), description: description.value }
    if (editing.value) await client.patch(`/api/workspaces/${editing.value.workspace_id}`, { ...body, version: editing.value.version })
    else await client.post('/api/workspaces', { ...body, domain_id: domain.currentDomain })
    visible.value = false; await load()
  } catch (e) { dialogError.value = message(e) }
  finally { saving.value = false }
}
async function toggle(row: Workspace) {
  // 用户确认期间可能切换知识域，确认后再次检查，避免在新域下发送旧操作。
  const action = row.status === 'active' ? 'archive' : 'restore', selectedDomain = domain.currentDomain
  try { await ElMessageBox.confirm(`${action === 'archive' ? '归档' : '恢复'}工作区“${row.title}”？`, '工作区管理') } catch { return }
  if (selectedDomain !== domain.currentDomain || saving.value) return
  saving.value = true
  try { await client.post(`/api/workspaces/${row.workspace_id}/${action}`, { version: row.version }); await load() }
  catch (e) { error.value = message(e) }
  finally { saving.value = false }
}
watch(() => domain.currentDomain, () => { visible.value = false; reload() }, { immediate: true })
</script>

<style scoped>
.toolbar { display: flex; gap: 12px; align-items: center; margin: 20px 0; }
.toolbar .el-input { max-width: 300px; }
.toolbar .el-select { width: 140px; }
.workbench {
  min-height: 100%;
  padding: 28px;
}

.workbench__hero {
  padding: 22px 24px;
  border: 1px solid var(--kb-border);
  border-radius: 10px;
  background: var(--kb-bg-card);
}

.workbench__eyebrow {
  margin: 0 0 6px;
  color: var(--kb-accent);
  font-size: 12px;
  font-weight: 600;
}

h2 {
  margin: 0;
  color: var(--kb-text-primary);
  font-size: 22px;
}

.workbench__hero > p:last-child,
.workbench__empty-text {
  color: var(--kb-text-secondary);
}

.workbench__hero > p:last-child {
  margin: 8px 0 0;
}

.workbench :deep(.el-empty) {
  min-height: 320px;
}

.workbench__empty-text {
  margin: 0;
  font-size: 13px;
}
</style>
