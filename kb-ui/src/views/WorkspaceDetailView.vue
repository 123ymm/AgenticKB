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
        <span class="saved">加工配置随执行结果保存</span>
        <el-button :loading="rerunning" :disabled="!selectedTable || !processingOf(selectedTable) || workspace?.status !== 'active'" @click="rerunSelectedChain">重跑当前加工链</el-button>
        <el-button type="primary" :disabled="!selectedTable || workspace?.status !== 'active'" @click="openDelivery">创建制品草稿</el-button>
      </div>
    </header>

    <div class="workspace-toolbar">
      <div class="view-switch">
        <button :class="{ active: viewMode === 'flow' }" :aria-pressed="viewMode === 'flow'" @click="viewMode = 'flow'">流程画布</button>
        <button :class="{ active: viewMode === 'content' }" :aria-pressed="viewMode === 'content'" @click="viewMode = 'content'">内容视图</button>
      </div>
      <span>{{ inputTables.length }} 个输入 · {{ steps.length }} 个加工步骤</span>
      <el-button text @click="inspectorVisible = !inspectorVisible">{{ inspectorVisible ? '收起配置' : '显示配置' }}</el-button>
      <el-button text :loading="loadingTables" @click="loadTables"><el-icon><Refresh /></el-icon>刷新</el-button>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" />

    <el-collapse class="execution-history">
      <el-collapse-item :title="activeExecution ? '执行中 · ' + activeExecution.next_step + '/' + activeExecution.total_steps + ' 步（点击查看）' : '执行记录（最近 100 轮）'" name="executions">
        <p>更新到此步会复用有效结果；重跑加工链会创建新一轮执行。取消在当前批次或步骤结束后生效，继续时保留已完成进度。</p>
        <el-table :data="executions" max-height="280">
          <el-table-column label="提交时间" min-width="165"><template #default="{ row }">{{ new Date(row.created_at).toLocaleString() }}</template></el-table-column>
          <el-table-column label="方式" width="80"><template #default="{ row }">{{ row.mode === 'rerun' ? '重新执行' : '更新结果' }}</template></el-table-column>
          <el-table-column prop="target_title" label="执行到步骤" min-width="120" />
          <el-table-column label="状态" width="100"><template #default="{ row }">{{ row.cancel_requested && ['queued', 'running'].includes(row.status) ? '正在停止' : executionLabels[row.status] }}</template></el-table-column>
          <el-table-column label="进度" min-width="180"><template #default="{ row }">{{ row.next_step }}/{{ row.total_steps }} 步 · {{ row.completed_batches }} 个 AI 批次 · 第 {{ row.attempts }} 次尝试</template></el-table-column>
          <el-table-column prop="error" label="错误" min-width="180" />
          <el-table-column label="操作" min-width="180"><template #default="{ row }">
            <el-button v-if="['queued', 'running'].includes(row.status)" text :disabled="row.cancel_requested || executionControlBusy" @click="controlExecution(row, 'cancel')">取消执行</el-button>
            <el-button v-if="['failed', 'cancelled'].includes(row.status)" text :disabled="!!activeExecution || executionControlBusy || workspace?.status !== 'active'" @click="controlExecution(row, 'retry')">从已保存进度继续</el-button>
            <template v-if="row.status === 'completed'"><el-button v-for="output in row.outputs || {}" :key="output.table_id" text @click="selectTable(output.table_id)">{{ output.name }}</el-button></template>
          </template></el-table-column>
        </el-table>
      </el-collapse-item>
    </el-collapse>

    <div class="workspace-grid" :class="{ 'content-mode': viewMode === 'content', 'inspector-hidden': !inspectorVisible }">
      <aside class="source-panel">
        <div class="panel-label"><span>输入来源</span><span>{{ inputTables.length }}</span></div>
        <button
          v-for="table in inputTables"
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
        <div class="panel-label"><span>加工结果</span><span>{{ tables.filter(t => t.source_ref?.processing).length }}</span></div>
        <button v-for="table in processedTables" :key="table.table_id" class="source-item" :class="{ selected: selectedId === table.table_id }" @click="selectTable(table.table_id)">
          <span><b>{{ table.title }}</b><small>{{ table.row_count }} 行 · {{ new Date(table.created_at).toLocaleString() }}</small></span>
        </button>
        <p v-if="!processedTables.length" class="side-empty">暂无加工结果</p>
        <el-button text :disabled="!selectedTable || workspace?.status !== 'active'" @click="openProcessing">＋ 添加加工节点</el-button>
      </aside>

      <main class="workspace-main">
        <div v-if="viewMode === 'flow' && inputTables.length" class="flow-area">
          <div class="flow-toolbar"><span>连线表示数据依赖 · 点击节点查看配置，点击输出查看结果</span><el-button size="small" :disabled="!selectedTable || workspace?.status !== 'active'" @click="openProcessing">添加节点</el-button></div>
          <VueFlow :nodes="workspaceNodes" :edges="workspaceEdges" :nodes-draggable="false" :nodes-connectable="false" :fit-view-on-init="true" class="workspace-flow">
            <template #node-workspace="{ data }">
              <div class="workspace-node" :class="{ active: data.active }" @click="data.select()">
                <Handle v-if="data.isStep" type="target" :position="Position.Left" />
                <div class="workspace-node-head"><b>{{ data.title }}</b><small>{{ data.status }}</small></div>
                <div v-if="data.input" class="workspace-node-input">{{ data.input }}</div>
                <button v-for="output in data.outputs" :key="output.id" class="workspace-node-output" @click.stop="selectTable(output.id)">{{ output.name }} <span>{{ output.count }}</span></button>
                <Handle type="source" :position="Position.Right" />
              </div>
            </template>
            <Background :gap="18" /><Controls />
          </VueFlow>
        </div>
        <template v-if="selectedTable">
          <section class="result-panel">
            <button class="preview-toggle" @click="previewVisible = !previewVisible">{{ previewVisible ? '收起数据预览' : '展开数据预览' }}</button>
            <div v-show="previewVisible || viewMode === 'content'">
            <el-alert v-if="selectedResultStep && selectedResultStep.state !== 'completed'" type="warning" :closable="false"
              :title="stepStateLabels[selectedResultStep.state] + '；当前显示上次保存的结果，请点击“更新到此步”。'" />
            <div class="result-head">
              <div><h3>{{ selectedTable.title }}</h3><p>{{ selectedTable.file_name }} / {{ selectedTable.sheet_name }}</p></div>
              <span>{{ rowResult.total }} 行 · 当前显示 {{ rowResult.items.length }} 行</span>
              <el-button size="small" @click="openIssues">依据与问题</el-button>
            </div>
            <div v-if="selectedResultStep" class="processing-chain">
              <span>本步骤输出：</span>
              <el-button v-for="output in stepOutputs(selectedResultStep)" :key="output.key" :type="output.table_id === selectedId ? 'primary' : 'default'" @click="selectTable(output.table_id)">{{ output.name }}</el-button>
            </div>
            <div class="table-wrap">
              <el-table :data="rowResult.items" size="small" :max-height="viewMode === 'content' ? 'calc(100vh - 280px)' : 390" empty-text="输入表没有数据行" @cell-dblclick="inspectCell">
                <el-table-column prop="source_row" label="原行" width="70" />
                <el-table-column label="依据 / 修正" width="150" fixed="left"><template #default="{ row }">
                  <el-button text size="small" @click="showLineage(row.source_row)">依据</el-button>
                  <el-button text size="small" :disabled="workspace?.status !== 'active'" @click="correctRow(row)">修正</el-button>
                </template></el-table-column>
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
              <el-pagination v-model:current-page="resultPage" :page-size="100" :total="rowResult.total" layout="prev, pager, next" @current-change="loadResultPage" />
            </div>
            </div>
          </section>
        </template>
        <div v-else-if="!inputTables.length" class="empty-canvas">
          <div class="empty-card">
            <el-icon><Files /></el-icon>
            <h3>{{ editingStep ? '此步骤尚未产生结果' : '把资料带进工作区' }}</h3>
            <p>接入第一份资料，再添加加工动作。</p>
            <el-button type="primary" :disabled="workspace?.status !== 'active'" @click="openSourceDialog">
              <el-icon><Plus /></el-icon>接入资料
            </el-button>
          </div>
        </div>
      </main>

      <aside v-show="inspectorVisible" class="inspector">
        <section v-if="processingVisible" class="inline-step-config">
      <div v-if="editingStep" class="step-actions">
        <div class="step-eyebrow">加工节点 <span class="step-status">{{ stepStateLabels[editingStep.state] }}</span></div>
        <h3 :title="editingStep.title">{{ editingStep.title }}</h3>
        <div><el-button size="small" :disabled="workspace?.status !== 'active' || stepExecuting" @click="executeStep(editingStep)">更新到此步</el-button><el-button size="small" @click="showStepHistory(editingStep)">运行历史</el-button></div>
        <el-button v-for="output in stepOutputs(editingStep)" :key="output.key" text @click="selectTable(output.table_id)">查看{{ output.name }}</el-button>
      </div>
      <el-form label-position="top" :disabled="workspace?.status !== 'active' || processingBusy">
        <el-form-item label="输入表"><el-select :model-value="processingInput?.table_id" @change="changeProcessingInput"><el-option v-for="table in tables" :key="table.table_id" :label="table.title" :value="table.table_id" /></el-select></el-form-item>
        <el-form-item label="结果名称"><el-input v-model="processingTitle" maxlength="100" /></el-form-item>
        <el-form-item label="加工动作"><el-select v-model="processingOperator" @change="processingPreview = null">
          <el-option label="筛选数据" value="filter" /><el-option label="选择列 / 删除列" value="select" />
          <el-option label="字段改名" value="rename" /><el-option label="去重（保留第一条）" value="deduplicate" />
          <el-option label="统一字段与类型" value="normalize" /><el-option label="合并两张表" value="merge" />
          <el-option label="关联两张表" value="join" /><el-option label="拆出章节" value="sections" />
          <el-option label="章节展开成列" value="expand" /><el-option label="AI 提取字段" value="extract" />
          <el-option label="人工修正" value="manual" />
        </el-select></el-form-item>
        <template v-if="processingOperator === 'filter'">
          <div class="filter-group"><div class="filter-heading">筛选条件 <small>仅保留符合条件的数据</small></div>
          <el-select v-model="processingField" placeholder="选择字段"><el-option v-for="c in processingInput?.schema_json" :key="c.column_id" :label="c.name" :value="c.column_id" /></el-select>
          <el-select v-model="processingCondition"><el-option label="等于" value="eq" /><el-option label="包含" value="contains" /><el-option label="为空" value="empty" /><el-option label="非空" value="not_empty" /><el-option label="大于" value="gt" /><el-option label="大于等于" value="gte" /><el-option label="小于" value="lt" /><el-option label="小于等于" value="lte" /></el-select>
          <el-input v-model="processingValue" placeholder="输入筛选值" />
          </div>
        </template>
        <template v-else-if="processingOperator === 'rename'">
          <el-form-item v-for="c in processingInput?.schema_json" :key="c.column_id" :label="c.name"><el-input v-model="processingNames[c.column_id]" /></el-form-item>
        </template>
        <el-checkbox-group v-else-if="['select', 'deduplicate'].includes(processingOperator)" v-model="processingColumns"><el-checkbox v-for="c in processingInput?.schema_json" :key="c.column_id" :value="c.column_id">{{ c.name }}</el-checkbox></el-checkbox-group>
        <template v-else-if="processingOperator === 'normalize'">
          <el-form-item v-for="mapping in extraConfig.mappings" :key="mapping.column_id" :label="mapping.column_id">
            <el-input v-model="mapping.name" placeholder="统一后的字段名" />
            <el-select v-model="mapping.type"><el-option v-for="t in ['text','number','date','bool']" :key="t" :label="typeLabel(t)" :value="t" /></el-select>
            <el-checkbox v-model="mapping.trim">去除首尾空白</el-checkbox>
          </el-form-item>
        </template>
        <template v-else-if="['merge','join'].includes(processingOperator)">
          <el-form-item label="第二输入绑定方式">
            <el-radio-group v-model="secondaryBinding" @change="changeSecondaryBinding">
              <el-radio value="snapshot">固定快照</el-radio><el-radio value="step">加工步骤（跟随最新结果）</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="secondaryBinding === 'snapshot'" label="第二张表"><el-select v-model="extraConfig.secondary_table_id">
            <el-option v-for="t in tables.filter(t => t.table_id !== selectedId)" :key="t.table_id" :label="t.title" :value="t.table_id" />
          </el-select></el-form-item>
          <el-form-item v-else label="第二输入步骤"><el-select v-model="extraConfig.secondary_step_id">
            <el-option v-for="s in steps.filter(s => s.step_id !== editingStep?.step_id)" :key="s.step_id" :label="s.title + ' · ' + stepStateLabels[s.state]" :value="s.step_id" />
          </el-select>
            <el-select v-model="extraConfig.secondary_output_key" placeholder="选择该步骤的输出">
              <el-option v-for="output in configuredOutputs(extraConfig.secondary_step_id)" :key="output.key" :label="output.name" :value="output.key" />
            </el-select>
            <p>执行时先更新依赖步骤，再使用它的最新结果。未产生结果的步骤需先执行一次，才能选择字段。</p>
          </el-form-item>
          <template v-if="processingOperator === 'merge'">
            <el-form-item v-for="c in processingInput?.schema_json" :key="c.column_id" :label="'右表哪一列对应：' + c.name">
              <el-select v-model="extraConfig.mapping[c.column_id]" clearable placeholder="不映射则为空"><el-option v-for="r in secondaryColumns" :key="r.column_id" :label="r.name" :value="r.column_id" /></el-select>
            </el-form-item>
          </template>
          <template v-else>
            <el-form-item label="左表关联字段"><el-select v-model="extraConfig.left_key"><el-option v-for="c in processingInput?.schema_json" :key="c.column_id" :label="c.name" :value="c.column_id" /></el-select></el-form-item>
            <el-form-item label="右表关联字段"><el-select v-model="extraConfig.right_key"><el-option v-for="c in secondaryColumns" :key="c.column_id" :label="c.name" :value="c.column_id" /></el-select></el-form-item>
            <el-select v-model="extraConfig.mode"><el-option label="左关联：保留全部左表记录" value="left" /><el-option label="内关联：仅保留匹配记录" value="inner" /></el-select>
            <p>按值精确匹配；重复键生成多条结果，空值不匹配。</p>
          </template>
        </template>
        <template v-else-if="['sections','expand','extract'].includes(processingOperator)">
          <el-form-item label="正文列"><el-select v-model="processingField"><el-option v-for="c in processingInput?.schema_json" :key="c.column_id" :label="c.name" :value="c.column_id" /></el-select></el-form-item>
          <template v-if="processingOperator !== 'extract'">
            <el-form-item label="拆分到几级标题（Markdown）"><el-input-number v-model="extraConfig.level" :min="1" :max="6" /></el-form-item>
            <el-input v-if="processingOperator === 'expand'" v-model="extraText" placeholder="要展开的章节标题，用逗号分隔" />
          </template>
          <template v-else>
            <el-input v-model="extraText" placeholder="抽取字段，用逗号分隔，例如：型号,功率,分类" />
            <el-input v-model="extraConfig.prompt" type="textarea" placeholder="补充抽取要求" />
            <p>使用平台模型；试跑最多 3 行，正式执行最多 100 行、10 万字符。每个抽取字段附带原文依据列。</p>
          </template>
        </template>
        <template v-else-if="processingOperator === 'manual'">
          <p>修改当前显示页的一处单元格；可继续添加人工修正步骤。</p>
          <el-select v-model="extraConfig.row" placeholder="选择行"><el-option v-for="r in processingInputRows" :key="r.source_row" :label="'第 ' + r.source_row + ' 行'" :value="r.source_row" /></el-select>
          <el-select v-model="processingField" placeholder="选择字段"><el-option v-for="c in processingInput?.schema_json" :key="c.column_id" :label="c.name" :value="c.column_id" /></el-select>
          <p>原值：{{ displayCell(processingInputRows.find(r => r.source_row === extraConfig.row)?.data[processingField]) }}</p>
          <el-input v-model="extraConfig.value" placeholder="新值" />
          <el-input v-model="extraConfig.reason" placeholder="修改原因（必填）" />
          <el-input v-model="extraConfig.evidence" placeholder="依据：原文片段、文件路径或说明（必填）" />
          <el-select v-model="extraConfig.identity_fields" multiple placeholder="用于识别同一记录的字段（默认核对其他全部字段）"><el-option v-for="c in (processingInput?.schema_json || []).filter(c => c.column_id !== processingField)" :key="c.column_id" :label="c.name" :value="c.column_id" /></el-select>
          <p>更新资料时按识别字段寻找同一记录，再核对原值。记录缺失、不唯一或原值变化时停止，保留旧人工结果；重新保存表示已核对当前输入。</p>
        </template>
        <el-divider>输出结果表</el-divider>
        <p>每个输出可保留不同字段并独立去重。留空字段选择表示保留全部字段；先试跑可获得新增字段。</p>
        <div v-for="(output, index) in outputDefinitions" :key="output.key" class="step-card">
          <el-input v-model="output.name" placeholder="结果表名称" maxlength="100" />
          <el-select v-model="output.columns" multiple clearable placeholder="保留字段（默认全部）">
            <el-option v-for="column in outputColumns" :key="column.column_id" :label="column.name" :value="column.column_id" />
          </el-select>
          <el-checkbox v-model="output.deduplicate">按输出字段去重</el-checkbox>
          <el-button :disabled="outputDefinitions.length === 1" @click="outputDefinitions.splice(index, 1)">移除此输出</el-button>
        </div>
        <el-button :disabled="outputDefinitions.length >= 8" @click="outputDefinitions.push({ key: newKey(), name: '结果表' + (outputDefinitions.length + 1), columns: [], deduplicate: false })">添加输出表</el-button>
      </el-form>
      <el-alert v-if="processingError" :title="processingError" type="error" :closable="false" />
      <template v-if="processingPreview">
        <el-button v-for="output in processingPreview.outputs || []" :key="output.key" @click="processingPreview = { ...processingPreview, ...output }">{{ output.name }} · {{ output.row_count }} 行</el-button>
        <p>试跑使用前 {{ processingPreview.sample_size || 50 }} 行输入，原表共 {{ processingPreview.input_total ?? '—' }} 行；样本结果 {{ processingPreview.row_count }} 行（显示前 50 行）。多表加工的第二张表也仅取前 50 行，正式结果以完整输入为准。</p>
        <el-table :data="processingPreview.rows" max-height="300"><el-table-column v-for="c in processingPreview.columns" :key="c.column_id" :label="c.name" min-width="120"><template #default="{ row }">{{ displayCell(row.data[c.column_id]) }}</template></el-table-column></el-table>
      </template>
      <div v-if="workspace?.status === 'active'" class="config-actions"><el-button :loading="processingBusy" @click="saveStepOnly">保存步骤配置</el-button><el-button :loading="processingBusy" @click="processSelected(true)">试跑预览</el-button><el-button type="primary" :loading="processingBusy" @click="processSelected(false)">执行并保存结果</el-button></div>
    </section>
        <template v-if="selectedTable && !processingVisible">
          <div class="inspector-head"><span class="type-tag">输入来源</span><h3>{{ selectedTable.title }}</h3><p>{{ selectedTable.source_kind === 'kb' ? '知识库目录' : 'Excel / CSV' }}</p></div>
          <div class="inspector-tabs"><button class="active">配置</button><button>来源</button></div>
          <div class="inspector-body">
            <template v-if="processingOf(selectedTable)">
              <label>加工记录</label><div class="read-field">{{ processingOf(selectedTable)?.operator }}</div>
              <p>此结果为已保存快照。选择前序节点可回看，并从该结果创建新的加工分支。</p>
              <el-button @click="reuseProcessing">复用本次加工配置</el-button>
            </template>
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
        <div v-else-if="!processingVisible" class="inspector-empty">选择一个输入来源或加工步骤查看配置。</div>
      </aside>
    </div>

    <footer class="workspace-foot">工作区半成品仅供制作协作；导出后仍需在知识制品内确认发布。</footer>
    <el-dialog v-model="cellVisible" title="查看完整内容" width="80%">
      <pre class="full-cell">{{ cellText }}</pre>
      <template #footer><el-button @click="cellVisible = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="deliveryVisible" title="创建表格知识制品草稿" width="720px" :close-on-click-modal="false">
      <el-alert title="首次创建私有草稿，责任人为当前登录用户。创建后请前往设计态检查并发布。" type="info" :closable="false" />
      <p>来源：{{ deliverySourceTitle }}</p>
      <el-input v-model="deliveryTitle" maxlength="200" placeholder="制品名称" :disabled="!!deliveryResult?.artifact_id || deliveryBusy" />
      <el-alert v-if="deliveryError" :title="deliveryError" type="error" :closable="false" />
      <template v-if="deliveryResult && !deliveryResult.artifact_id">
        <p>共 {{ deliveryResult.row_count }} 行、{{ deliveryResult.columns?.length }} 列；以下预览前 20 行。责任人：{{ deliveryResult.owner_user_id }}</p>
        <el-alert v-if="deliveryResult.warnings?.length" :title="warningText(deliveryResult.warnings)" type="warning" :closable="false" />
        <el-table :data="deliveryResult.rows" max-height="320">
          <el-table-column v-for="column in deliveryResult.columns" :key="column.column_id" :label="column.name" min-width="130">
            <template #default="{ row }">{{ displayCell(row.data[column.name]) }}</template>
          </el-table-column>
        </el-table>
      </template>
      <el-alert v-if="deliveryResult?.artifact_id" title="该结果已创建制品草稿，可以前往设计态检查。" type="success" :closable="false" />
      <template #footer>
        <el-button @click="deliveryVisible = false">关闭</el-button>
        <el-button v-if="deliveryResult?.artifact_id" type="primary" @click="router.push({ name: 'artifact-detail', params: { artifactId: deliveryResult.artifact_id } })">前往设计态</el-button>
        <el-button v-else type="primary" :loading="deliveryBusy" :disabled="!deliveryResult || !deliveryTitle.trim()" @click="confirmDelivery">确认创建草稿</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="stepHistoryVisible" title="步骤运行历史（最近 100 次）" width="650px">
      <el-table :data="stepHistory">
        <el-table-column prop="created_at" label="时间" min-width="180" />
        <el-table-column prop="config_version" label="配置版本" />
        <el-table-column label="类型"><template #default="{ row }">{{ row.config?._is_preview ? '样本试跑' : '正式执行' }}</template></el-table-column>
        <el-table-column prop="status" label="状态" />
        <el-table-column prop="error" label="错误" />
        <el-table-column label="结果"><template #default="{ row }">
          <el-button v-if="row.config?._preview_result" @click="historicalPreview = row.config._preview_result">查看试跑</el-button>
          <template v-if="row.config?._outputs && Object.keys(row.config._outputs).length">
            <el-button v-for="(output, key) in row.config._outputs" :key="key" @click="selectTable(output.table_id); stepHistoryVisible = false">{{ output.name }}</el-button>
          </template>
          <el-button v-else-if="row.output_table_id" @click="selectTable(row.output_table_id); stepHistoryVisible = false">查看快照</el-button>
        </template></el-table-column>
      </el-table>
      <el-table v-if="historicalPreview" :data="historicalPreview.rows" max-height="300">
        <el-table-column v-for="c in historicalPreview.columns" :key="c.column_id" :label="c.name" min-width="120"><template #default="{ row }">{{ displayCell(row.data[c.column_id]) }}</template></el-table-column>
      </el-table>
    </el-dialog>
    <el-drawer v-model="issuesVisible" title="依据与问题" size="65%">
      <p>检查整张结果表；空缺是待核对提示。选择业务编号等字段后，可检查同一业务键下的内容冲突。标记已核对只保存说明，不改写数据。</p>
      <el-select v-model="issueKeys" multiple placeholder="选择业务键（可选）"><el-option v-for="c in selectedTable?.schema_json || []" :key="c.column_id" :label="c.name" :value="c.column_id" /></el-select>
      <el-button :loading="issuesBusy" @click="issuePage = 1; loadIssues()">重新检查</el-button>
      <el-alert v-if="reviewError" :title="reviewError" type="error" :closable="false" />
      <p v-if="issueReport">共 {{ issueReport.total }} 项，{{ issueReport.open_count ?? issueReport.total }} 项待核对。</p>
      <el-table :data="issueReport?.items || []" v-loading="issuesBusy">
        <el-table-column label="类型" width="110"><template #default="{ row }">{{ issueLabels[row.kind] || row.kind }}</template></el-table-column>
        <el-table-column prop="source_row" label="行" width="70" />
        <el-table-column prop="message" label="问题" min-width="220" />
        <el-table-column label="状态" width="100"><template #default="{ row }">{{ reviewLabels[row.status] || row.status }}</template></el-table-column>
        <el-table-column label="处理" min-width="210"><template #default="{ row }">
          <el-button v-if="row.source_row != null" text @click="showLineage(row.source_row)">依据</el-button>
          <el-button v-if="row.ordinal != null" text :disabled="workspace?.status !== 'active'" @click="correctIssue(row)">修正</el-button>
          <el-button v-if="!issueReport?.restricted && workspace?.status === 'active'" text :disabled="issuesBusy" @click="markIssue(row)">{{ row.status === 'open' ? '核对说明' : '重新打开' }}</el-button>
        </template></el-table-column>
      </el-table>
      <el-pagination v-model:current-page="issuePage" :page-size="100" :total="issueReport?.total || 0" layout="prev, pager, next" @current-change="loadIssues" />
      <h3>审阅与人工修改记录（最近 100 条）</h3>
      <el-table :data="issueReport?.reviews || []">
        <el-table-column prop="created_at" label="时间" min-width="160" />
        <el-table-column prop="created_by" label="操作人" />
        <el-table-column label="操作"><template #default="{ row }">{{ reviewLabels[row.action] }}</template></el-table-column>
        <el-table-column prop="note" label="说明" min-width="180" />
      </el-table>
    </el-drawer>
    <el-drawer v-model="lineageVisible" title="这一行的依据与修改记录" size="60%" append-to-body>
      <el-alert v-if="lineageError" :title="lineageError" type="error" :closable="false" />
      <div v-loading="lineageBusy">
        <h3>来源链</h3>
        <p v-for="(node, index) in lineageData?.nodes || []" :key="index">{{ node.title || '引用缺失' }} · 第 {{ node.source_row }} 行 {{ node.operator ? '· ' + node.operator : '' }} <b v-if="node.broken">{{ node.message || '引用已断开' }}</b></p>
        <h3>原始资料快照</h3>
        <section v-for="origin in lineageData?.origins || []" :key="origin.table_id + ':' + origin.source_row">
          <b>{{ origin.document_name || origin.file_name }} · {{ origin.sheet_name }} · 第 {{ origin.source_row }} 行</b>
          <p>以下为导入时保存的内容；不代表原文件的最新版本。</p>
          <el-descriptions :column="1" border><el-descriptions-item v-for="c in origin.columns" :key="c.column_id" :label="c.name"><span style="white-space: pre-wrap; overflow-wrap: anywhere">{{ displayCell(origin.data[c.column_id]) }}</span></el-descriptions-item></el-descriptions>
        </section>
        <h3>AI 抽取依据</h3>
        <p v-for="e in lineageData?.evidence || []" :key="e.field"><b>{{ e.field }}：</b>{{ displayCell(e.text) }}</p>
        <h3>人工修改记录</h3>
        <div v-for="r in lineageData?.corrections || []" :key="r.review_id">
          <p>{{ r.created_by }} · {{ r.created_at }} · {{ r.detail.column_id }}</p>
          <p>原值：{{ displayCell(r.detail.before) }} → 人工值：{{ displayCell(r.detail.after) }}</p>
          <p>原因：{{ r.note }}；依据：{{ r.detail.evidence }}</p>
        </div>
      </div>
    </el-drawer>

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
import { computed, markRaw, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { VueFlow, Handle, Position } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import '@vue-flow/controls/dist/style.css'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadRequestOptions } from 'element-plus'
import { ArrowLeft, Delete, Files, FolderOpened, Grid, Link, Plus, Refresh, UploadFilled } from '@element-plus/icons-vue'
import { apiErrorDetail } from '@/api/proxyClient'
import { rerunWorkspaceChain } from '@/api/workspaces'
import { inspectWorkspaceTable, getWorkspaceLineage, reviewWorkspaceIssue, type WorkspaceIssue, type WorkspaceIssueReport, type WorkspaceLineage } from '@/api/workspaces'
import { listWorkspaceExecutions, submitWorkspaceExecution, controlWorkspaceExecution, type WorkspaceExecution } from '@/api/workspaces'
import { deliverWorkspaceResult, type WorkspaceDelivery } from '@/api/workspaces'
import { listWorkspaceSteps, saveWorkspaceStep, executeWorkspaceStep, workspaceStepRuns, type WorkspaceStep } from '@/api/workspaces'
import {
  confirmWorkspaceExcel, confirmWorkspaceKb, getWorkspace, getWorkspaceTable, listWorkspaceKbDocuments,
  listWorkspaceKbFolders, listWorkspaceKbs, listWorkspaceTableRows, listWorkspaceTables,
  previewWorkspaceExcel, previewWorkspaceKb, removeWorkspaceTable, uploadWorkspaceExcel,
  type Workspace, type WorkspaceInputRow, type WorkspaceInputTable,
  type WorkspaceKbDocument, type WorkspaceKbFolder, type WorkspaceKbSummary,
  type WorkspacePreview, type WorkspaceUpload,
} from '@/api/workspaces'

const props = defineProps<{ workspaceId: string }>()
const issuesVisible = ref(false), issuesBusy = ref(false), issuePage = ref(1), issueKeys = ref<string[]>([])
const issueReport = ref<WorkspaceIssueReport>(), reviewError = ref('')
const lineageVisible = ref(false), lineageBusy = ref(false), lineageError = ref(''), lineageData = ref<WorkspaceLineage>()
const issueLabels: Record<string, string> = { missing: '空缺', duplicate: '重复', conflict: '业务键冲突', execution_failed: '加工失败', source_unavailable: '引用或权限异常', import_warning: '导入问题' }
const reviewLabels: Record<string, string> = { open: '待核对', resolved: '已核对', ignored: '已忽略', reopened: '重新打开', corrected: '人工修正' }
async function openIssues() { issuesVisible.value = true; issuePage.value = 1; await loadIssues() }
async function loadIssues() {
  const id = selectedId.value
  if (!id) return
  issuesBusy.value = true; reviewError.value = ''
  try { const result = await inspectWorkspaceTable(props.workspaceId, id, issueKeys.value, (issuePage.value - 1) * 100); if (id === selectedId.value) issueReport.value = result }
  catch (cause) { reviewError.value = await friendlyError(cause) }
  finally { issuesBusy.value = false }
}
async function showLineage(row: number) {
  lineageVisible.value = true; lineageBusy.value = true; lineageData.value = undefined; lineageError.value = ''
  try { lineageData.value = await getWorkspaceLineage(props.workspaceId, selectedId.value, row) }
  catch (cause) { lineageError.value = await friendlyError(cause) }
  finally { lineageBusy.value = false }
}
async function markIssue(issue: WorkspaceIssue) {
  const id = selectedId.value
  let note: string
  try { note = (await ElMessageBox.prompt('填写核对说明。此操作保留原数据，实际改值请使用人工修正。', '问题核对', { inputValidator: v => !!v?.trim() || '请填写说明' })).value }
  catch { return }
  issuesBusy.value = true
  try {
    await reviewWorkspaceIssue(props.workspaceId, id, { issue_key: issue.issue_key, action: issue.status === 'open' ? 'resolved' : 'reopened', note, key_fields: issueKeys.value })
    await loadIssues()
  } catch (cause) { reviewError.value = await friendlyError(cause) }
  finally { issuesBusy.value = false }
}
async function correctRow(row: WorkspaceInputRow, column?: string) {
  if (!await allowSelection()) return
  issuesVisible.value = false; openProcessing(); processingOperator.value = 'manual'
  await nextTick()
  processingField.value = column || selectedTable.value?.schema_json[0]?.column_id || ''
  extraConfig.value = { ...extraConfig.value, row: row.source_row, value: row.data[processingField.value], reason: '', evidence: '', identity_fields: [] }
  processingTitle.value = `${selectedTable.value?.title} · 人工修正`
  cleanConfig = ''
}
async function correctIssue(issue: WorkspaceIssue) {
  if (issue.ordinal == null) return
  resultPage.value = Math.floor(issue.ordinal / 100) + 1
  await loadResultPage()
  const row = rowResult.value.items.find(r => r.source_row === issue.source_row)
  if (row) await correctRow(row, issue.column_id)
}
const viewMode = ref<'flow' | 'content'>('flow')
const inspectorVisible = ref(true), previewVisible = ref(false)
const processingInput = ref<WorkspaceInputTable>(), processingInputRows = ref<WorkspaceInputRow[]>([])
const cellVisible = ref(false), cellText = ref('')
let configRequest = 0
function inspectCell(row: WorkspaceInputRow, column: { label: string }) {
  const field = selectedTable.value?.schema_json.find(c => c.name === column.label)
  if (!field) return
  cellText.value = displayCell(row.data[field.column_id]); cellVisible.value = true
}
async function changeProcessingInput(id: string) {
  const request = ++configRequest
  try {
    const [table, rows] = await Promise.all([getWorkspaceTable(props.workspaceId, id), listWorkspaceTableRows(props.workspaceId, id)])
    if (request !== configRequest) return false
    processingInput.value = table; processingInputRows.value = rows.items; processingPreview.value = null
    return true
  } catch (cause) { if (request === configRequest) processingError.value = await friendlyError(cause); return false }
}
const deliveryVisible = ref(false), deliveryBusy = ref(false), deliveryError = ref('')
const deliveryTitle = ref(''), deliveryTableId = ref(''), deliverySourceTitle = ref('')
const deliveryResult = ref<WorkspaceDelivery>()
async function openDelivery() {
  if (!selectedTable.value) return
  deliveryTableId.value = selectedTable.value.table_id
  deliveryTitle.value = selectedTable.value.title
  deliverySourceTitle.value = selectedTable.value.title
  deliveryError.value = ''; deliveryResult.value = undefined; deliveryVisible.value = true; deliveryBusy.value = true
  try { deliveryResult.value = await deliverWorkspaceResult(props.workspaceId, deliveryTableId.value, deliveryTitle.value, true) }
  catch (cause) { deliveryError.value = await friendlyError(cause) }
  finally { deliveryBusy.value = false }
}
async function confirmDelivery() {
  if (deliveryBusy.value) return
  deliveryBusy.value = true; deliveryError.value = ''
  try {
    deliveryResult.value = await deliverWorkspaceResult(props.workspaceId, deliveryTableId.value, deliveryTitle.value, false)
    await loadTables()
  } catch (cause) { deliveryError.value = await friendlyError(cause) }
  finally { deliveryBusy.value = false }
}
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

const processingVisible = ref(false), processingBusy = ref(false), processingError = ref('')
const processingTitle = ref(''), processingOperator = ref('filter'), processingField = ref(''), processingCondition = ref('eq'), processingValue = ref('')
const processingColumns = ref<string[]>([]), processingNames = ref<Record<string, string>>({})
const processingPreview = ref<WorkspacePreview | null>(null)
const outputDefinitions = ref<{ key: string; name: string; columns: string[]; deduplicate: boolean }[]>([])
const outputColumns = ref<NonNullable<WorkspaceInputTable['schema_json']>>([])
watch(outputDefinitions, () => { processingPreview.value = null }, { deep: true })
function stepOutputs(step: WorkspaceStep) {
  return step.latest_outputs ? Object.entries(step.latest_outputs).map(([key, o]) => ({ key, ...o }))
    : step.latest_table_id ? [{ key: 'main', name: '结果表', table_id: step.latest_table_id }] : []
}
const workspaceNodes = computed(() => {
  const depths = new Map<string, number>()
  const nodes: any[] = inputTables.value.map((table, i) => ({ id: `input-${table.table_id}`, type: 'workspace', position: { x: 40, y: 40 + i * 210 }, data: { title: table.title, status: '输入来源', active: selectedId.value === table.table_id && !processingVisible.value, select: () => selectTable(table.table_id), outputs: [{ id: table.table_id, name: table.sheet_name || '输入表', count: table.row_count }] } }))
  steps.value.forEach((step, i) => {
    const depth = step.parent_step_id ? (depths.get(step.parent_step_id) ?? 0) + 1 : 1
    depths.set(step.step_id, depth)
    nodes.push({ id: `step-${step.step_id}`, type: 'workspace', position: { x: 40 + depth * 340, y: 40 + i * 210 }, data: { isStep: true, title: step.title, status: stepStateLabels[step.state], input: inputLabel(step), active: editingStep.value?.step_id === step.step_id && processingVisible.value, select: () => editStep(step), outputs: stepOutputs(step).map(o => ({ id: o.table_id, name: o.name, count: tables.value.find(t => t.table_id === o.table_id)?.row_count ?? '' })) } })
  })
  return nodes
})
const workspaceEdges = computed(() => steps.value.flatMap(step => {
  const source = step.parent_step_id ? `step-${step.parent_step_id}` : step.input_table_id ? `input-${step.input_table_id}` : ''
  return source && workspaceNodes.value.some(node => node.id === source) ? [{ id: `edge-${step.step_id}`, source, target: `step-${step.step_id}`, type: 'smoothstep' }] : []
}))
function configuredOutputs(id: string) {
  return steps.value.find(s => s.step_id === id)?.config.outputs || [{ key: 'main', name: '结果表' }]
}
function inputLabel(step: WorkspaceStep) {
  const first = step.parent_step_id ? steps.value.find(s => s.step_id === step.parent_step_id)?.title : tables.value.find(t => t.table_id === step.input_table_id)?.title
  const second = step.config.secondary_step_id ? steps.value.find(s => s.step_id === step.config.secondary_step_id)?.title : tables.value.find(t => t.table_id === step.config.secondary_table_id)?.title
  const firstPort = step.parent_step_id ? configuredOutputs(step.parent_step_id).find((o: any) => o.key === (step.config.parent_output_key || 'main'))?.name : ''
  const secondPort = step.config.secondary_step_id ? configuredOutputs(step.config.secondary_step_id).find((o: any) => o.key === (step.config.secondary_output_key || 'main'))?.name : ''
  return [first ? first + (firstPort ? ' / ' + firstPort : '') : '', second ? second + (secondPort ? ' / ' + secondPort : '') : ''].filter(Boolean).join(' + ')
}
function stepForTable(id: string) { return steps.value.find(s => stepOutputs(s).some(o => o.table_id === id)) }
const extraConfig = ref<Record<string, any>>({}), extraText = ref('')
const secondaryBinding = ref('snapshot')
function changeSecondaryBinding() {
  delete extraConfig.value.secondary_table_id
  delete extraConfig.value.secondary_step_id
  extraConfig.value.mapping = {}; extraConfig.value.right_key = ''
}
const secondaryColumns = computed(() => {
  const tableId = secondaryBinding.value === 'step'
    ? stepOutputs(steps.value.find(s => s.step_id === extraConfig.value.secondary_step_id) || { latest_table_id: null } as WorkspaceStep).find(o => o.key === (extraConfig.value.secondary_output_key || 'main'))?.table_id
    : extraConfig.value.secondary_table_id
  return tables.value.find(t => t.table_id === tableId)?.schema_json || []
})
watch(processingOperator, (operator) => {
  if (operator === 'normalize' && !extraConfig.value.mappings?.length)
    extraConfig.value.mappings = processingInput.value?.schema_json.map(c => ({ ...c, trim: true })) || []
  if (!extraConfig.value.mapping) extraConfig.value.mapping = {}
})
function configuredOperator() {
  const config: Record<string, any> = { ...extraConfig.value, columns: processingColumns.value, names: processingNames.value, field: processingField.value, condition: processingCondition.value, value: processingValue.value }
  if (processingOperator.value === 'expand') config.headings = extraText.value.split(/[,，]/).map(s => s.trim()).filter(Boolean)
  if (processingOperator.value === 'extract') config.fields = extraText.value.split(/[,，]/).map(s => s.trim()).filter(Boolean)
  if (processingOperator.value === 'manual') {
    const row = processingInputRows.value.find(r => r.source_row === extraConfig.value.row)
    config.corrections = [{ source_row: extraConfig.value.row, column_id: processingField.value,
      before: row?.data[processingField.value] ?? null, value: extraConfig.value.value,
      reason: extraConfig.value.reason, evidence: extraConfig.value.evidence, identity_fields: extraConfig.value.identity_fields || [] }]
  }
  config.outputs = outputDefinitions.value
  config.secondary_output_key = config.secondary_output_key || 'main'
  return config
}
const steps = ref<WorkspaceStep[]>([]), editingStep = ref<WorkspaceStep>()
let cleanConfig = ''
function configSignature() {
  return JSON.stringify([processingInput.value?.table_id, processingTitle.value, processingOperator.value,
    processingColumns.value, processingNames.value, processingField.value, processingCondition.value,
    processingValue.value, extraConfig.value, extraText.value, outputDefinitions.value])
}
async function allowSelection(nextStep?: string) {
  if (!processingVisible.value || (nextStep && nextStep === editingStep.value?.step_id) || !cleanConfig || configSignature() === cleanConfig) return true
  try { await ElMessageBox.confirm('当前配置尚未保存，切换会放弃这些修改。是否继续？', '未保存的配置', { type: 'warning' }); return true }
  catch { return false }
}
const selectedResultStep = computed(() => stepForTable(selectedId.value))
const stepExecuting = ref(false), stepHistoryVisible = ref(false), stepHistory = ref<any[]>([])
const stepStateLabels: Record<string, string> = { unexecuted: '未执行', pending: '配置已修改，待执行', stale: '上游已变化，待更新', completed: '已完成', failed: '执行失败，请查看历史' }
async function refreshSteps() { steps.value = await listWorkspaceSteps(props.workspaceId) }
async function showStepHistory(step: WorkspaceStep) {
  historicalPreview.value = null
  try { stepHistory.value = await workspaceStepRuns(props.workspaceId, step.step_id); stepHistoryVisible.value = true }
  catch (cause) { error.value = await friendlyError(cause) }
}
async function editStep(step: WorkspaceStep, showResult = true) {
  if (showResult && !await allowSelection(step.step_id)) return
  if (editingStep.value?.step_id === step.step_id && processingVisible.value) {
    if (showResult && step.latest_table_id) await selectTable(step.latest_table_id, false)
    return
  }
  const parent = steps.value.find(s => s.step_id === step.parent_step_id)
  const input = step.input_table_id || (parent ? stepOutputs(parent).find(o => o.key === (step.config.parent_output_key || 'main'))?.table_id : undefined)
  if (!input) { ElMessage.warning('请先执行上游步骤'); return }
  if (showResult && step.latest_table_id) await selectTable(step.latest_table_id, false)
  else if (showResult) { selectedId.value = ''; selectedTable.value = undefined; rowResult.value = { items: [], total: 0 } }
  const expectedSelection = selectedId.value
  if (!await changeProcessingInput(input)) return
  if (selectedId.value !== expectedSelection) return
  inspectorVisible.value = true; processingVisible.value = true; processingError.value = ''; processingPreview.value = null; editingStep.value = step
  outputColumns.value = processingInput.value?.schema_json || []
  processingTitle.value = step.title; processingOperator.value = step.operator
  outputDefinitions.value = JSON.parse(JSON.stringify(step.config.outputs || [{ key: 'main', name: '结果表', columns: [], deduplicate: false }]))
  processingColumns.value = [...(step.config.columns || [])]; processingNames.value = { ...step.config.names }
  processingField.value = step.config.field || ''; processingCondition.value = step.config.condition || 'eq'
  processingValue.value = step.config.value || ''
  extraConfig.value = { mappings: [], mapping: {}, ...JSON.parse(JSON.stringify(step.config)) }
  secondaryBinding.value = step.config.secondary_step_id ? 'step' : 'snapshot'
  extraText.value = (step.config.headings || step.config.fields || []).join(',')
  const correction = step.config.corrections?.[0]
  if (correction) { extraConfig.value = { ...extraConfig.value, ...correction, row: correction.source_row }; processingField.value = correction.column_id }
  await nextTick(); cleanConfig = configSignature()
}
async function saveConfiguredStep() {
  // 已保存的配置无需再次增加版本，避免试跑后正式执行把有效结果误标为过期。
  if (editingStep.value && cleanConfig && configSignature() === cleanConfig) return editingStep.value
  const parent = stepForTable(processingInput.value?.table_id || '')
  const config = configuredOperator()
  if (parent) config.parent_output_key = stepOutputs(parent).find(o => o.table_id === processingInput.value?.table_id)?.key || 'main'
  const saved = await saveWorkspaceStep(props.workspaceId, {
    title: processingTitle.value, operator: processingOperator.value,
    config,
    version: editingStep.value?.version || 1,
    parent_step_id: parent?.step_id || null, input_table_id: parent ? null : processingInput.value?.table_id,
  }, editingStep.value?.step_id)
  editingStep.value = saved; await refreshSteps(); cleanConfig = configSignature(); return saved
}
async function saveStepOnly() {
  if (processingBusy.value) return
  processingBusy.value = true; processingError.value = ''
  try { await saveConfiguredStep(); ElMessage.success('步骤配置已保存') }
  catch (cause) { processingError.value = await friendlyError(cause) }
  finally { processingBusy.value = false }
}
const executions = ref<WorkspaceExecution[]>([]), executionControlBusy = ref(false)
const historicalPreview = ref<WorkspacePreview | null>(null)
const activeExecution = computed(() => executions.value.find(r => ['queued', 'running'].includes(r.status)))
const executionLabels: Record<string, string> = { queued: '等待执行', running: '执行中', completed: '已完成', failed: '失败', cancelled: '已取消' }
let executionTimer: ReturnType<typeof setTimeout> | undefined
let executionDisposed = false
async function refreshExecutions() {
  const previous = executions.value
  executions.value = await listWorkspaceExecutions(props.workspaceId)
  if (previous.some(p => ['queued', 'running'].includes(p.status) && executions.value.some(n => n.execution_id === p.execution_id && !['queued', 'running'].includes(n.status)))) {
    await loadTables()
  }
}
async function pollExecutions() {
  try { await refreshExecutions() }
  catch (cause) { error.value = await friendlyError(cause) }
  finally { if (!executionDisposed) executionTimer = setTimeout(pollExecutions, 2500) }
}
async function controlExecution(row: WorkspaceExecution, action: 'cancel' | 'retry') {
  executionControlBusy.value = true
  try { await controlWorkspaceExecution(props.workspaceId, row.execution_id, action); await refreshExecutions() }
  catch (cause) { error.value = await friendlyError(cause) }
  finally { executionControlBusy.value = false }
}
const executionKeys = new Map<string, string>()
async function queueExecution(step: WorkspaceStep, mode: 'update' | 'rerun') {
  const request = `${step.step_id}:${step.version}:${mode}`
  const key = executionKeys.get(request) || newKey()
  executionKeys.set(request, key)
  await submitWorkspaceExecution(props.workspaceId, step.step_id, mode, key)
  executionKeys.delete(request)
  await refreshExecutions()
  ElMessage.success('已提交后台执行，可在执行记录中查看进度和结果')
}
async function executeStep(step: WorkspaceStep, mode: 'update' | 'rerun' = 'update') {
  if (stepExecuting.value) return
  stepExecuting.value = true; error.value = ''
  try {
    await queueExecution(step, mode)
  } catch (cause) { error.value = await friendlyError(cause) }
  finally { stepExecuting.value = false }
}
const processingKey = ref(''), resultPage = ref(1)
const rerunning = ref(false)
const rerunKeys = new Map<string, string>()
async function rerunSelectedChain() {
  const currentStep = stepForTable(selectedId.value)
  if (currentStep) { await executeStep(currentStep, 'rerun'); return }
  const tableId = selectedId.value
  if (!tableId || rerunning.value) return
  try { await ElMessageBox.confirm('将从原始输入快照重新执行这条加工链，并保留所有旧结果。', '重跑加工链') }
  catch { return }
  rerunning.value = true
  const key = rerunKeys.get(tableId) || newKey()
  rerunKeys.set(tableId, key)
  try {
    const result = await rerunWorkspaceChain(props.workspaceId, tableId, key)
    rerunKeys.delete(tableId)
    await loadTables(); await selectTable(result.table_id)
    ElMessage.success('加工链已重跑，旧结果仍可回看')
  } catch (cause) { error.value = await friendlyError(cause) }
  finally { rerunning.value = false }
}
type Processing = { parent_table_id: string; operator: string; config: { columns?: string[]; names?: Record<string, string>; field?: string; condition?: string; value?: string } }
function processingOf(table: WorkspaceInputTable): Processing | undefined { return table.source_ref?.processing as Processing | undefined }
const inputTables = computed(() => tables.value.filter(t => !processingOf(t)))
const processedTables = computed(() => tables.value.filter(t => processingOf(t)))
async function loadResultPage() {
  const id = selectedId.value
  try {
    const result = await listWorkspaceTableRows(props.workspaceId, id, (resultPage.value - 1) * 100)
    if (id === selectedId.value) rowResult.value = result
  } catch (cause) { error.value = await friendlyError(cause) }
}
async function reuseProcessing() {
  if (!selectedTable.value) return
  const saved = processingOf(selectedTable.value)
  if (!saved) return
  await selectTable(saved.parent_table_id)
  if (selectedTable.value.table_id !== saved.parent_table_id) return
  openProcessing(); processingOperator.value = saved.operator
  processingColumns.value = saved.config.columns || []
  processingNames.value = { ...saved.config.names }
  processingField.value = saved.config.field || ''
  processingCondition.value = saved.config.condition || 'eq'
  processingValue.value = saved.config.value || ''
}
watch([processingTitle, processingOperator, processingColumns, processingNames, processingField, processingCondition, processingValue, extraConfig, extraText], () => {
  processingPreview.value = null; processingKey.value = newKey()
}, { deep: true })
function openProcessing() {
  processingInput.value = selectedTable.value; processingInputRows.value = rowResult.value.items
  secondaryBinding.value = 'snapshot'
  editingStep.value = undefined
  if (!selectedTable.value) return
  outputDefinitions.value = [{ key: 'main', name: '结果表', columns: [], deduplicate: false }]
  outputColumns.value = selectedTable.value.schema_json
  extraConfig.value = { mappings: selectedTable.value.schema_json.map(c => ({ ...c, trim: true })), mapping: {}, mode: 'left', level: 2 }
  extraText.value = ''
  processingTitle.value = `${selectedTable.value.title} · 加工`
  processingColumns.value = selectedTable.value.schema_json.map(c => c.column_id)
  processingNames.value = Object.fromEntries(selectedTable.value.schema_json.map(c => [c.column_id, c.name]))
  processingField.value = processingColumns.value[0] || ''
  processingKey.value = newKey()
  processingPreview.value = null; processingError.value = ''; processingVisible.value = true
  void nextTick(() => { cleanConfig = configSignature() })
}
async function processSelected(trial: boolean) {
  if (!processingInput.value || processingBusy.value) return
  processingBusy.value = true; processingError.value = ''
  try {
    if (trial) {
      const step = await saveConfiguredStep()
      const trialResult = await executeWorkspaceStep(props.workspaceId, step.step_id, true)
      if (trialResult.failed) { processingError.value = trialResult.error; return }
      processingPreview.value = trialResult
      outputColumns.value = processingPreview.value?.available_columns || processingPreview.value?.columns || []
      return
    }
    if (!trial) {
      const step = await saveConfiguredStep()
      await queueExecution(step, 'update')
      return
    }
  } catch (cause) { processingError.value = await friendlyError(cause) }
  finally { processingBusy.value = false }
}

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
    await refreshSteps()
    if (selectedId.value && !tables.value.some(item => item.table_id === selectedId.value)) {
      selectedId.value = ''; selectedTable.value = undefined; rowResult.value = { items: [], total: 0 }
    }
  } catch (cause) { error.value = await friendlyError(cause) }
  finally { loadingTables.value = false }
}

async function selectTable(tableId: string, configure = true): Promise<void> {
  if (configure && !await allowSelection(stepForTable(tableId)?.step_id)) return
  if (configure) configRequest++
  resultPage.value = 1
  selectedId.value = tableId; error.value = ''
  try {
    const [meta, rows] = await Promise.all([
      getWorkspaceTable(props.workspaceId, tableId),
      listWorkspaceTableRows(props.workspaceId, tableId),
    ])
    if (selectedId.value === tableId) {
      selectedTable.value = meta; rowResult.value = rows
      if (configure) {
        const step = stepForTable(tableId)
        if (step) await editStep(step, false)
        else { processingVisible.value = false; editingStep.value = undefined }
      }
    }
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

onMounted(() => { void loadWorkspace() })
onMounted(() => { void pollExecutions() })
onUnmounted(() => { executionDisposed = true; if (executionTimer) clearTimeout(executionTimer) })
</script>

<style scoped>
.flow-area { min-width:0; }
.flow-toolbar { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:10px 16px; color:var(--kb-text-tertiary); font-size:12px; }
.workspace-flow { height: min(65vh, 650px); min-height:420px; background:var(--kb-bg-page); }
.workspace-node { width:230px; border:1px solid var(--kb-border); border-radius:10px; background:var(--kb-bg-card); box-shadow:0 4px 16px rgba(15,23,42,.08); cursor:pointer; overflow:visible; }
.workspace-node.active { border-color:var(--kb-accent); }
.workspace-node-head { padding:14px; }
.workspace-node-head b, .workspace-node-head small { display:block; overflow-wrap:anywhere; }
.workspace-node-head small { margin-top:5px; color:var(--kb-text-tertiary); }
.workspace-node-input { padding:8px 14px; color:var(--kb-text-tertiary); border-top:1px solid var(--kb-border); font-size:11px; }
.workspace-node-output { display:flex; justify-content:space-between; width:100%; padding:10px 14px; border:0; border-top:1px solid var(--kb-border); background:transparent; color:var(--kb-accent); text-align:left; cursor:pointer; }

.workspace-grid { grid-template-columns: 170px minmax(0, 1fr) 320px !important; }
.workspace-grid.inspector-hidden { grid-template-columns: 170px minmax(0, 1fr) !important; }
.preview-toggle { width: 100%; padding: 9px 16px; border: 0; color: var(--kb-accent); background: var(--kb-bg-card); text-align: left; cursor: pointer; }
.workflow-overview { overflow: auto; max-height: 38vh; }
.flow-cards { flex-wrap: nowrap !important; width: max-content; min-width: 100%; }
.flow-card { flex: 0 0 190px; }
.canvas { min-height: 42vh !important; max-height: 65vh; overflow: auto; }
.canvas .source-node { min-width: 280px; }
.inspector { max-height: 70vh; overflow: auto; }
/* 节点配置面板 */
.inspector { background: #fff; }
.inline-step-config { padding: 22px 20px 12px !important; font-family: "Microsoft YaHei", "PingFang SC", sans-serif; color: #24334b; }
.step-actions { padding-bottom: 18px !important; margin-bottom: 22px !important; }
.step-eyebrow { display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:10px; color:#8391a6; font-size:12px; font-weight:500; }
.step-status { color:#27836e; background:#eaf7f2; border-radius:12px; padding:3px 9px; font-size:11px; }
.step-actions h3 { margin:0 0 15px !important; font-size:16px !important; line-height:1.45; font-weight:600; letter-spacing:.1px; }
.step-actions :deep(.el-button) { border-radius:6px; }
.step-actions > .el-button { margin:8px 0 0; padding-left:0; color:#3d78d8; }
.inline-step-config :deep(.el-form-item) { margin-bottom:18px; }
.inline-step-config :deep(.el-form-item__label) { padding:0 0 7px; line-height:1.4; color:#53647d; font-size:12px; font-weight:600; }
.inline-step-config :deep(.el-input__wrapper), .inline-step-config :deep(.el-select__wrapper) { min-height:36px; border-radius:6px; }
.filter-group { display:grid; gap:9px; margin:4px 0 20px; padding:14px; border:1px solid #e5ebf3; border-radius:8px; background:#f8fafc; }
.filter-heading { color:#40516b; font-size:12px; font-weight:600; }
.filter-heading small { display:block; margin-top:4px; color:#98a4b6; font-size:11px; font-weight:400; }
.config-actions { gap:8px !important; padding:14px 0 4px !important; border-top:1px solid #e9eef4; }
.config-actions :deep(.el-button) { margin:0; }
.config-actions :deep(.el-button--primary) { width:100%; }
.content-mode .canvas-top { display: none; }
.inline-step-config { padding: 16px; max-height: calc(100vh - 180px); overflow: auto; }
.inline-step-config .el-select { width: 100%; }
.config-actions { display: flex; flex-wrap: wrap; gap: 8px; position: sticky; bottom: 0; padding: 12px 0; background: var(--kb-bg-card); }
.workflow-overview { padding: 16px; background: var(--kb-bg-page); }
.flow-cards { display: flex; flex-wrap: wrap; gap: 14px; }
.flow-card { width: 190px; padding: 12px; border: 1px solid var(--kb-border); border-radius: 8px; background: var(--kb-bg-card); color: var(--kb-text-primary); text-align: left; }
.flow-card.active { border-color: var(--kb-accent); }
.flow-card small { display: block; margin: 6px 0; }
.step-select { border: 0; background: transparent; color: var(--kb-accent); cursor: pointer; text-align: left; }
.full-cell { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 65vh; overflow: auto; line-height: 1.8; }
@media(max-width: 1100px) { .workspace-grid { grid-template-columns: 150px minmax(0,1fr) !important; } }
.step-list-item { display:flex; width:100%; align-items:center; justify-content:space-between; gap:6px; padding:9px 8px; border:0; border-radius:6px; background:transparent; color:var(--kb-text-primary); text-align:left; cursor:pointer; }
.step-list-item:hover, .step-list-item.selected { background:var(--kb-accent-soft); color:var(--kb-accent); }
.step-list-item span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.step-list-item small { flex:none; color:var(--kb-text-tertiary); font-size:10px; }
.step-actions { padding-bottom:14px; margin-bottom:14px; border-bottom:1px solid var(--kb-border); }
.step-actions h3 { margin:0 0 5px; font-size:14px; overflow-wrap:anywhere; }
.step-actions > span { display:block; margin-bottom:10px; color:var(--kb-text-tertiary); font-size:11px; }
.step-card { margin: 10px 0; padding: 8px; border: 1px solid var(--kb-border); border-radius: 6px; }
.step-card b,.step-card small { display: block; margin-bottom: 7px; }
.step-card small { color: var(--kb-text-secondary); }
.step-card .el-button { margin: 3px; }
.processing-chain { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 20px; }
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
