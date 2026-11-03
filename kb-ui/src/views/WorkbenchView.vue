<template>
  <section class="workbench">
    <div class="workbench__inner">
    <header class="workbench__hero">
      <div class="hero-copy">
        <div class="workbench__eyebrow"><span class="eyebrow-dot"></span> KNOWLEDGE WORKSPACE <span class="eyebrow-line"></span> 知识制作</div>
        <h1>让资料，成为知识<span class="title-dot">.</span></h1>
        <p>在工作区中汇集资料、加工整理，将成果交付为知识制品。</p>
        <el-button class="hero-button" type="primary" :disabled="!domain.currentDomain" @click="open()"><el-icon><Plus /></el-icon>新建工作区 <span class="button-arrow">↗</span></el-button>
      </div>
      <div class="hero-visual" aria-hidden="true">
        <div class="visual-orbit visual-orbit--one"></div><div class="visual-orbit visual-orbit--two"></div>
        <div class="visual-card visual-card--back"><span></span><i></i><i></i></div>
        <div class="visual-card visual-card--front"><div class="visual-card-head"><span class="visual-icon">✳</span><span>KNOWLEDGE<br><b>WORKSPACE</b></span></div><div class="visual-rule"></div><div class="visual-lines"><i></i><i></i><i></i></div><div class="visual-tag">FROM DATA TO KNOWLEDGE <b>↗</b></div></div>
        <span class="visual-spark visual-spark--one">✳</span><span class="visual-spark visual-spark--two">✧</span>
      </div>
    </header>

    <div class="section-heading"><div><div class="section-kicker"><span></span> YOUR WORKSPACES</div><h2>我的工作区 <span class="heading-count">{{ items.length }}</span></h2><p>管理你的整理任务，随时继续上次的工作。</p></div><span class="section-note">{{ status === 'active' ? '进行中的工作区' : '已归档的工作区' }}</span></div>
    <div class="workspace-panel">
    <div class="toolbar">
      <el-input v-model="query" placeholder="搜索工作区名称" clearable @change="reload"><template #prefix><el-icon><Search /></el-icon></template></el-input>
      <el-select v-model="status" aria-label="工作区状态" @change="reload"><el-option label="进行中" value="active" /><el-option label="已归档" value="archived" /></el-select>
      <el-button class="refresh-button" :loading="loading" @click="load"><el-icon><Refresh /></el-icon>刷新</el-button>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-table v-loading="loading" :data="items" class="workspace-table">
      <el-table-column label="工作区" min-width="260"><template #default="{ row }"><div class="workspace-name"><span class="workspace-icon"><el-icon><FolderOpened /></el-icon></span><div><button class="workspace-link" @click="enter(row)">{{ row.title }}</button><div class="workspace-subtitle">工作区 · {{ row.status === 'active' ? '进行中' : '已归档' }}</div></div></div></template></el-table-column>
      <el-table-column label="用途说明" min-width="260" show-overflow-tooltip><template #default="{ row }"><span class="description">{{ row.description || '暂无用途说明' }}</span></template></el-table-column>
      <el-table-column label="状态" width="125"><template #default="{ row }"><span class="status-pill" :class="{ archived: row.status === 'archived' }"><i></i>{{ row.status === 'active' ? '进行中' : '已归档' }}</span></template></el-table-column>
      <el-table-column label="操作" width="250" align="right"><template #default="{ row }">
        <div class="row-actions">
          <el-button type="primary" plain size="small" @click="enter(row)">打开工作区</el-button>
          <el-button size="small" @click="open(row)">{{ row.status === 'active' ? '编辑' : '查看' }}</el-button>
          <el-dropdown trigger="click" :disabled="saving" @command="toggle(row)">
            <el-button size="small" aria-label="更多操作">更多 ···</el-button>
            <template #dropdown><el-dropdown-menu><el-dropdown-item>{{ row.status === 'active' ? '归档工作区' : '恢复工作区' }}</el-dropdown-item></el-dropdown-menu></template>
          </el-dropdown>
        </div>
      </template></el-table-column>
      <template #empty><div class="empty-state"><span class="empty-icon"><el-icon><FolderOpened /></el-icon></span><b>{{ query ? '没有找到相关工作区' : status === 'archived' ? '暂无已归档的工作区' : '还没有工作区' }}</b><p>{{ query ? '试试其他名称，或清除搜索条件。' : status === 'archived' ? '归档后的工作区会显示在这里。' : '创建一个工作区，开始整理你的资料。' }}</p><el-button v-if="!query && status === 'active'" type="primary" plain :disabled="!domain.currentDomain" @click="open()">新建工作区</el-button></div></template>
    </el-table>
    <div class="panel-footer"><span>本页 {{ items.length }} 个工作区</span><div class="pagination"><el-button :disabled="page === 0 || loading" @click="page--; load()">上一页</el-button><span>第 {{ page + 1 }} 页</span><el-button :disabled="items.length < 50 || loading" @click="page++; load()">下一页</el-button></div></div>
    </div>
    </div>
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
import { FolderOpened, Plus, Refresh, Search } from '@element-plus/icons-vue'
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
 .row-actions { display:flex; align-items:center; gap:8px; white-space:nowrap; }
.row-actions :deep(.el-button) { margin:0; min-height:32px; }
/* 工作台概览：沿用现有操作与数据，只调整页面的视觉层次。 */
.workbench { min-height:100%; padding:36px clamp(24px,4vw,64px) 64px; color:#182b3c; background:#f4f7fa; }
.workbench__inner { max-width:1600px; margin:auto; }
.workbench__hero { position:relative; overflow:hidden; min-height:250px; display:flex; align-items:center; padding:36px 48px; border:1px solid #dce9eb; border-radius:16px; background:linear-gradient(110deg,#fff 0%,#f7fcfb 55%,#e7f4f3 100%); }
.hero-copy { position:relative; z-index:1; }
.workbench__eyebrow { display:flex; align-items:center; gap:9px; color:#288783; font-size:10px; font-weight:700; letter-spacing:.16em; }
.eyebrow-dot { width:7px; height:7px; border-radius:50%; background:#20a49b; box-shadow:0 0 0 4px #dff3ef; }.eyebrow-line { width:23px; height:1px; background:#94c4bf; }
h1 { margin:17px 0 10px; font-size:clamp(28px,2.2vw,38px); letter-spacing:-.05em; line-height:1.25; font-weight:750; color:#142b38; }.title-dot { color:#18a397; }.hero-copy > p { margin:0; color:#71838c; font-size:14px; line-height:1.7; }
.hero-button.el-button { height:42px; margin-top:24px; padding:0 17px; border-color:#158e85; border-radius:8px; background:#158e85; font-weight:600; box-shadow:0 5px 12px #178e8529; }.hero-button .el-icon { margin-right:7px; }.button-arrow { margin-left:20px; opacity:.8; }
.hero-visual { position:absolute; right:8%; top:0; width:360px; height:100%; }.visual-orbit { position:absolute; border:1px solid #a5d7d055; border-radius:50%; }.visual-orbit--one { width:260px; height:260px; top:-4px; left:40px; }.visual-orbit--two { width:340px; height:340px; top:-45px; left:0; }
.visual-card { position:absolute; border-radius:12px; }.visual-card--back { width:145px; height:155px; top:45px; left:77px; padding:18px; background:#c7e6e1; transform:rotate(-11deg); }.visual-card--back span,.visual-card--back i { display:block; height:5px; margin:12px 0; border-radius:5px; background:#94c9c1; }.visual-card--back span { width:32px; height:32px; border-radius:8px; }
.visual-card--front { box-sizing:border-box; width:170px; height:174px; top:42px; left:126px; padding:19px; background:#fff; border:1px solid #e2f0ee; box-shadow:0 18px 40px #33776d24; transform:rotate(5deg); }.visual-card-head { display:flex; align-items:center; gap:10px; color:#72938e; font-size:8px; line-height:1.5; letter-spacing:.1em; }.visual-card-head b { color:#315d58; }.visual-icon { display:grid; place-items:center; width:34px; height:34px; border-radius:9px; background:#d9f3ed; color:#158f83; font-size:20px; }.visual-rule { height:1px; margin:14px 0; background:#edf3f2; }.visual-lines i { display:block; width:85%; height:5px; margin-bottom:8px; border-radius:5px; background:#e2eeec; }.visual-lines i:nth-child(2) { width:65%; }.visual-lines i:nth-child(3) { width:76%; }.visual-tag { display:flex; justify-content:space-between; margin-top:14px; color:#9bb7b3; font-size:7px; letter-spacing:.07em; }.visual-tag b { color:#1c9d90; font-size:15px; }.visual-spark { position:absolute; color:#45a99d; }.visual-spark--one { top:35px; right:10px; font-size:23px; }.visual-spark--two { bottom:30px; left:45px; font-size:24px; }
.section-heading { display:flex; align-items:end; justify-content:space-between; gap:20px; margin:43px 0 20px; }.section-kicker { display:flex; align-items:center; gap:7px; color:#91a2a7; font-size:10px; font-weight:700; letter-spacing:.14em; }.section-kicker span { width:15px; height:2px; background:#21a49a; }.section-heading h2 { margin:8px 0 5px; color:#1a2d3a; font-size:22px; letter-spacing:-.02em; }.heading-count { display:inline-block; vertical-align:3px; margin-left:6px; padding:2px 8px; border-radius:20px; background:#e2f3f0; color:#198e84; font-size:11px; }.section-heading p { margin:0; color:#91a0a7; font-size:13px; }.section-note { color:#9aabb0; font-size:12px; }
.workspace-panel { overflow:hidden; border:1px solid #e1eaed; border-radius:13px; background:#fff; box-shadow:0 5px 24px #233d4e08; }.toolbar { display:flex; gap:10px; align-items:center; padding:20px 24px; margin:0; }.toolbar .el-input { max-width:300px; }.toolbar .el-select { width:145px; }.toolbar :deep(.el-input__wrapper),.toolbar :deep(.el-select__wrapper) { min-height:38px; border-radius:7px; box-shadow:0 0 0 1px #dfe8eb inset; }.refresh-button { height:38px; border-color:#e1e9eb; color:#647c84; }.refresh-button .el-icon { margin-right:6px; }
.workspace-table { --el-table-border-color:#edf2f3; --el-table-header-bg-color:#f9fbfb; --el-table-row-hover-bg-color:#f8fcfb; --el-table-text-color:#425b65; --el-table-header-text-color:#90a1a6; }.workspace-table :deep(th.el-table__cell) { height:43px; font-size:12px; font-weight:500; }.workspace-table :deep(td.el-table__cell) { padding:17px 0; }.workspace-table :deep(.cell) { padding-left:24px; padding-right:24px; }.workspace-name { display:flex; align-items:center; gap:13px; }.workspace-icon,.empty-icon { display:grid; place-items:center; flex:none; width:42px; height:42px; border-radius:11px; background:#e6f5f1; color:#198f83; font-size:19px; }.workspace-link { display:block; padding:0; border:0; background:none; color:#263f49; font-size:14px; font-weight:650; text-align:left; cursor:pointer; }.workspace-link:hover { color:#168f84; }.workspace-subtitle { margin-top:3px; color:#a2b0b4; font-size:11px; }.description { color:#71878e; font-size:13px; }.status-pill { display:inline-flex; align-items:center; gap:6px; padding:4px 9px; border-radius:20px; background:#edf8f4; color:#218f75; font-size:11px; }.status-pill i { width:6px; height:6px; border-radius:50%; background:#32ad88; }.status-pill.archived { background:#f1f4f5; color:#8a999e; }.status-pill.archived i { background:#a9b5b8; }
.row-actions { justify-content:flex-end; }.row-actions :deep(.el-button--primary.is-plain) { --el-button-text-color:#168f84; --el-button-bg-color:#eff9f6; --el-button-border-color:#cdebe4; --el-button-hover-bg-color:#168f84; --el-button-hover-border-color:#168f84; }
.panel-footer { display:flex; justify-content:space-between; align-items:center; padding:16px 24px; color:#9aabb0; font-size:12px; }.pagination { display:flex; align-items:center; gap:12px; color:#6d828a; }.pagination .el-button { height:32px; border-color:#e5ecee; }.empty-state { display:flex; min-height:240px; flex-direction:column; align-items:center; justify-content:center; padding:30px; color:#36505a; line-height:1.5; }.empty-icon { width:54px; height:54px; margin-bottom:15px; font-size:24px; }.empty-state p { margin:8px 0 16px; color:#9aabb0; font-size:12px; }
@media (max-width:900px) { .workbench { padding:24px; }.workbench__hero { padding:30px; }.hero-visual { opacity:.45; right:-90px; }.hero-copy { max-width:65%; }.section-note { display:none; } }
@media (max-width:600px) { .workbench { padding:16px; }.workbench__hero { min-height:230px; padding:24px; }.hero-copy { max-width:100%; }.hero-visual { opacity:.12; }.toolbar { flex-wrap:wrap; padding:16px; }.toolbar .el-input { max-width:none; }.section-heading { margin-top:30px; }.panel-footer { gap:12px; flex-wrap:wrap; padding:16px; } }
</style>
