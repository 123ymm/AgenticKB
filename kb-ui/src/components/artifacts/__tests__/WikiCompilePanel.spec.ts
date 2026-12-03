import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { shallowMount } from '@vue/test-utils'
import type { VueWrapper } from '@vue/test-utils'

const state = vi.hoisted(() => ({
  api: {
    listWikiSources: vi.fn(),
    upsertWikiSource: vi.fn(),
    deleteWikiSource: vi.fn(),
    startCompile: vi.fn(),
    compileStatus: vi.fn(),
    saveWikiCandidate: vi.fn(),
    wikiCompileSettings: vi.fn(),
    advanceWikiCompile: vi.fn(),
    confirmToc: vi.fn(),
    cancelCompile: vi.fn(),
    rewriteWikiPages: vi.fn(),
    applyWikiRebuild: vi.fn(),
    listWikiPageCandidates: vi.fn(),
    getWikiPageCandidate: vi.fn(),
    decideWikiPageCandidate: vi.fn(),
  },
  kbApi: { listKbs: vi.fn() },
  domainStore: {
    currentDomain: 'plant-a',
    enabledDomains: [
      { domain_id: 'plant-a', display_name: '甲域', enabled: true },
      { domain_id: 'plant-b', display_name: '乙域', enabled: true },
    ],
  },
  ui: { confirm: vi.fn(), success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}))

vi.mock('@/api/artifacts', () => ({ useArtifactsApi: () => state.api }))
vi.mock('@/api/kb', () => ({ useKbApi: () => state.kbApi }))
vi.mock('@/stores/domain', () => ({ useDomainStore: () => state.domainStore }))
vi.mock('@/api/proxyClient', () => ({ apiErrorDetail: async () => 'mock-error' }))
vi.mock('element-plus', () => ({
  ElMessageBox: { confirm: state.ui.confirm },
  ElMessage: {
    success: state.ui.success, error: state.ui.error, warning: state.ui.warning,
  },
}))

import WikiCompilePanel from '../WikiCompilePanel.vue'
import WikiCandidateEditor from '../WikiCandidateEditor.vue'
import WikiCompileSettingsDialog from '../WikiCompileSettingsDialog.vue'
import WikiCompileReport from '../WikiCompileReport.vue'
import WikiPageCandidateReview from '../WikiPageCandidateReview.vue'
import WikiTocEditor from '../WikiTocEditor.vue'
import type {
  WikiCandidateLeaf, WikiCompileConfig, WikiCompileStatus, WikiPageCandidateDetail, WikiSource,
  WikiTocSection, WikiTocTree,
} from '@/types/artifacts'

const TOKEN = '2026-10-16T08:00:00+00:00'
const COMPILE_CONFIG: WikiCompileConfig = {
  cluster: { assignment_threshold: 0.62, merge_threshold: 0.85, max_cluster_size: 100 },
  toc_top_clusters: 150, toc_target_pages: null, writing_units_per_cluster: 12,
  pages_per_batch: 25, special_page_limits: { glossary: 30, open_question: 20 },
}
const COMPILE_SETTINGS = {
  config: COMPILE_CONFIG, defaults: COMPILE_CONFIG, limits: {}, directory_instruction: '', schema_token: TOKEN,
}

interface PanelVm {
  addDomain: string
  addKbId: string
  addDirs: string[]
  saveSource: () => Promise<void>
  removeSource: (src: WikiSource) => Promise<void>
  startCompile: () => Promise<void>
  cancelCompile: () => Promise<void>
}

interface TocVm {
  sections: Array<{
    section_title: string
    page_hints: Array<{ title: string; cluster_ids: string[]; page_type: string; included: boolean }>
  }>
  pageCount: number
  canConfirm: boolean
  confirm: () => void
}

/** 三态 dirty 的绑定源（干净 / 已变化 / 不可读）。 */
function sourcesFixture(): WikiSource[] {
  return [
    {
      kb_id: 'kb-1', kb_title: '厂务知识库', status: 'active',
      scope: { directories: ['docs/net'] }, fingerprint: {},
      created_by: 'u1', created_at: '2026-10-16T08:00:00+00:00',
      dirty: false, unreadable: false,
    },
    {
      kb_id: 'kb-2', kb_title: '运维库', status: 'active',
      scope: { directories: [] }, fingerprint: {},
      created_by: 'u1', created_at: '2026-10-16T08:00:00+00:00',
      dirty: true, unreadable: false,
    },
    {
      kb_id: 'kb-3', kb_title: null, status: 'active',
      scope: { directories: ['x'] }, fingerprint: null,
      created_by: 'u1', created_at: '2026-10-16T08:00:00+00:00',
      dirty: null, unreadable: true,
    },
  ]
}

const kbFixture = [
  { id: 'kb-1', name: '厂务知识库', document_count: 3, my_role: 'editor' },
  { id: 'kb-9', name: '乙域新库', document_count: 1, my_role: 'owner' },
]

/** fake timers 下的微任务冲刷（挂载 onMounted / api mock 链全为微任务）。 */
async function flush(times = 8): Promise<void> {
  for (let i = 0; i < times; i++) await Promise.resolve()
}

function mountPanel(canWrite = true, artifactId = 'art-1'): VueWrapper {
  return shallowMount(WikiCompilePanel, {
    props: { artifactId, canWrite, expectedUpdatedAt: TOKEN },
  })
}

beforeEach(() => {
  vi.useFakeTimers()
  state.api.listWikiSources.mockReset().mockResolvedValue(sourcesFixture())
  state.api.upsertWikiSource.mockReset().mockResolvedValue({ kb_id: 'kb-9' })
  state.api.deleteWikiSource.mockReset().mockResolvedValue(undefined)
  state.api.startCompile.mockReset().mockResolvedValue({ batch_id: 'b1', state: 'preparing' })
  state.api.compileStatus.mockReset().mockResolvedValue(
    { batch_id: 'b0', state: 'completed', stats: {}, conflicts: [] } as WikiCompileStatus)
  state.api.wikiCompileSettings.mockReset()
  state.api.advanceWikiCompile.mockReset()
  state.api.confirmToc.mockReset().mockResolvedValue({ state: 'writing' })
  state.api.cancelCompile.mockReset().mockResolvedValue({ state: 'cancelled' })
  state.api.applyWikiRebuild.mockReset().mockResolvedValue({ state: 'completed' })
  state.kbApi.listKbs.mockReset().mockResolvedValue(kbFixture)
  state.ui.confirm.mockReset().mockResolvedValue('confirm')
  state.ui.success.mockReset()
  state.ui.error.mockReset()
  state.ui.warning.mockReset()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('WikiCompilePanel', () => {
  it('部分重编失败时展示缺失页并允许应用成功结果', async () => {
    state.api.compileStatus.mockResolvedValueOnce({
      batch_id: 'rebuild-1', state: 'awaiting_rebuild_apply',
      failed_toc_pages: [{ node_id: 'node-1', page_key: 'missing', title: '缺失的页面' }],
    })
    const wrapper = mountPanel()
    await flush()

    const decision = wrapper.get('[data-test="wiki-rebuild-decision"]')
    expect(decision.text()).toContain('缺失的页面')
    expect(decision.text()).toContain('保留旧草稿')
    await decision.get('[data-test="wiki-rebuild-apply"]').trigger('click')
    await flush()
    expect(state.api.applyWikiRebuild).toHaveBeenCalledWith('art-1', 'rebuild-1')
    expect(wrapper.emitted('changed')).toHaveLength(1)
    expect(wrapper.find('[data-test="wiki-rebuild-decision"]').exists()).toBe(false)
  })

  it('沿用确认目录重写时提交本轮参数，并可打开历史更新建议', async () => {
    const config: WikiCompileConfig = {
      cluster: { assignment_threshold: 0.62, merge_threshold: 0.85, max_cluster_size: 100 },
      toc_top_clusters: 150, toc_target_pages: null, writing_units_per_cluster: 12,
      pages_per_batch: 25, special_page_limits: { glossary: 30, open_question: 20 },
    }
    const batches = [{ batch_id: 'b0', state: 'completed', created_at: TOKEN, candidate_count: 1 }]
    const scope = { machine_pages: 1, manual_pages: 1, missing_pages: 0 }
    state.api.compileStatus.mockResolvedValueOnce({
      batch_id: 'b0', state: 'completed', can_rewrite: true, compile_config_snapshot: config,
      page_candidate_batches: batches, rewrite_scope: scope,
    })
    state.api.wikiCompileSettings.mockResolvedValueOnce({
      config: { ...config, pages_per_batch: 10 }, defaults: config, limits: {}, schema_token: TOKEN,
    })
    state.api.rewriteWikiPages.mockResolvedValueOnce({ batch_id: 'b1', state: 'writing' })
    const wrapper = mountPanel()
    await flush()
    await wrapper.get('[data-test="wiki-review-page-candidates"]').trigger('click')
    const review = wrapper.getComponent(WikiPageCandidateReview)
    expect(review.props('batches')).toEqual(batches)
    review.vm.$emit('close')
    await wrapper.get('[data-test="wiki-rewrite-pages"]').trigger('click')
    await flush()
    const dialog = wrapper.getComponent(WikiCompileSettingsDialog)
    expect(dialog.props('mode')).toBe('rewrite')
    expect(dialog.props('settings')?.config).toEqual(config)
    expect(dialog.props('rewriteScope')).toEqual(scope)
    const edited = { ...config, writing_units_per_cluster: 16 }
    dialog.vm.$emit('submit', edited)
    await flush()
    expect(state.api.rewriteWikiPages).toHaveBeenCalledWith('art-1', 'b0', { schema_token: TOKEN, config: edited })
    wrapper.unmount()
  })

  it('审阅时展示新旧正文，用户点击应用后才提交页面令牌', async () => {
    const summary = { candidate_id: 'c1', page_key: 'supply', title: '供电', page_type: 'topic' }
    const before = { title: '供电', page_type: 'topic', body_md: '原页面内容', frontmatter: {}, provenance: [] }
    const detail: WikiPageCandidateDetail = {
      ...summary, status: 'pending', before, after: { ...before, body_md: '建议页面内容' },
      expected_updated_at: TOKEN, diagnostics: [], diff_hunks: ['- 原页面内容', '+ 建议页面内容'], diff_truncated: false,
    }
    state.api.listWikiPageCandidates.mockReset()
      .mockResolvedValueOnce({ candidates: [{ ...summary, status: 'pending' }] })
      .mockResolvedValueOnce({ candidates: [{ ...summary, status: 'applied' }] })
    state.api.getWikiPageCandidate.mockReset()
      .mockResolvedValueOnce(detail).mockResolvedValueOnce({ ...detail, status: 'applied' })
    state.api.decideWikiPageCandidate.mockReset().mockResolvedValueOnce({ status: 'applied' })
    const wrapper = shallowMount(WikiPageCandidateReview, {
      props: { artifactId: 'art-1', batches: [{ batch_id: 'b0', state: 'completed', created_at: TOKEN, candidate_count: 1 }] },
      global: { stubs: {
        ElDialog: { template: '<div><slot /><slot name="footer" /></div>' },
        ElButton: { template: '<button><slot /></button>' },
      }, directives: { loading: () => {} } },
    })
    await flush()
    expect(wrapper.text()).toContain('原页面内容')
    expect(wrapper.text()).toContain('建议页面内容')
    expect(state.api.decideWikiPageCandidate).not.toHaveBeenCalled()
    await wrapper.get('[data-test="wiki-page-candidate-apply"]').trigger('click')
    await flush(16)
    expect(state.api.decideWikiPageCandidate).toHaveBeenCalledWith('art-1', 'b0', 'c1', 'apply', TOKEN)
    expect(wrapper.emitted('applied')).toHaveLength(1)
    expect(wrapper.find('[data-test="wiki-page-candidate-apply"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('聚类后显示独立生成入口，并提交当前批次和 schema 令牌', async () => {
    state.api.compileStatus.mockResolvedValueOnce({ batch_id: 'cluster-1', state: 'awaiting_clusters',
      clusters: [{ cluster_id: 'c1', label: '供电', members: 3 }] })
    state.api.wikiCompileSettings.mockResolvedValue(COMPILE_SETTINGS)
    state.api.advanceWikiCompile.mockResolvedValueOnce({ batch_id: 'cluster-1', state: 'generating_toc' })
    const wrapper = mountPanel()
    await flush()
    expect(wrapper.find('[data-test="wiki-cluster-review"]').exists()).toBe(true)
    expect(state.api.confirmToc).not.toHaveBeenCalled()
    const actions = wrapper.get('[data-test="wiki-directory-actions"]')
    await actions.get('[data-test="wiki-directory-settings"]').trigger('click')
    await flush()
    const dialog = wrapper.getComponent(WikiCompileSettingsDialog)
    expect(dialog.props('mode')).toBe('generate-toc')
    const edited = { ...COMPILE_CONFIG, toc_target_pages: 3 }
    dialog.vm.$emit('submit', edited, '按产品分组')
    await flush()
    expect(state.api.advanceWikiCompile).toHaveBeenCalledWith('art-1', 'generate-toc', {
      batch_id: 'cluster-1', toc_version: undefined, schema_token: TOKEN,
      config: edited, directory_instruction: '按产品分组',
    })
    wrapper.unmount()
  })

  it('从目录区直接生成，不经过配置弹窗', async () => {
    state.api.compileStatus.mockResolvedValueOnce({ batch_id: 'cluster-1', state: 'awaiting_clusters' })
    state.api.wikiCompileSettings.mockResolvedValueOnce(COMPILE_SETTINGS)
    state.api.advanceWikiCompile.mockResolvedValueOnce({ batch_id: 'cluster-1', state: 'generating_toc' })
    const wrapper = mountPanel()
    await flush()
    await wrapper.get('[data-test="wiki-directory-actions"] [data-test="wiki-generate-toc"]').trigger('click')
    await flush()
    expect(wrapper.findComponent(WikiCompileSettingsDialog).exists()).toBe(false)
    expect(state.api.advanceWikiCompile).toHaveBeenCalledWith('art-1', 'generate-toc', {
      batch_id: 'cluster-1', toc_version: undefined, schema_token: TOKEN,
      config: COMPILE_CONFIG, directory_instruction: '',
    })
    wrapper.unmount()
  })

  it('在目录编辑器底部调整写作参数，提交后仍等待确认目录', async () => {
    const candidate: WikiTocTree<WikiCandidateLeaf> = { format_version: 2, nodes: [
      { type: 'page', node_id: 'page', title: '排查', page_type: 'topic', cluster_ids: ['c1'] },
    ] }
    const stage = { batch_id: 'b1', state: 'awaiting_toc', toc_version: 1, toc_candidate: candidate }
    const edited = { ...COMPILE_CONFIG, writing_units_per_cluster: 16 }
    state.api.compileStatus.mockResolvedValueOnce({ ...stage, compile_config_snapshot: COMPILE_CONFIG })
      .mockResolvedValueOnce({ ...stage, batch_id: 'b2', compile_config_snapshot: edited })
    state.api.wikiCompileSettings.mockResolvedValueOnce(COMPILE_SETTINGS)
    state.api.advanceWikiCompile.mockResolvedValueOnce({ batch_id: 'b2', state: 'awaiting_toc' })
    const wrapper = shallowMount(WikiCompilePanel, {
      props: { artifactId: 'art-1', canWrite: true },
      global: { stubs: { WikiCandidateEditor: false } },
    })
    await flush()
    expect(wrapper.get('[data-test="wiki-directory-actions"]').text()).toContain('重新生成目录')
    const footer = wrapper.get('[data-test="wiki-candidate-editor"] .wiki-candidate__foot')
    expect(footer.text()).toContain('确认目录，开始写作')
    await footer.get('[data-test="wiki-writing-settings"]').trigger('click')
    await flush()
    const dialog = wrapper.getComponent(WikiCompileSettingsDialog)
    expect(dialog.props('mode')).toBe('adjust-writing')
    dialog.vm.$emit('submit', edited)
    await flush()
    expect(state.api.advanceWikiCompile).toHaveBeenCalledWith('art-1', 'adjust-writing', {
      batch_id: 'b1', toc_version: 1, schema_token: TOKEN, config: edited, directory_instruction: undefined,
    })
    expect(state.api.confirmToc).not.toHaveBeenCalled()
    expect(wrapper.getComponent(WikiCandidateEditor).props('candidate')).toEqual(candidate)
    wrapper.unmount()
  })

  it('目录节点可拖动，只有已关联或发生重名的页面显示写入目标', async () => {
    const leaf = (id: string, title: string): WikiCandidateLeaf => ({
      type: 'page', node_id: id, title, page_type: 'topic', cluster_ids: ['c1'],
    })
    const candidate: WikiTocTree<WikiCandidateLeaf> = { format_version: 2, nodes: [
      { type: 'group', node_id: 'group', title: '供电', children: [
        leaf('p1', '供电配置'), leaf('p2', '供电配置！'), { ...leaf('p3', '巡检'), page_key: 'inspection' },
        leaf('p4', '规格'),
      ] },
    ] }
    state.api.compileStatus.mockResolvedValueOnce({
      batch_id: 'b1', state: 'awaiting_toc', toc_version: 1, toc_candidate: candidate,
      toc_page_types: ['topic'], toc_existing_pages: [
        { page_key: 'inspection', title: '巡检', page_type: 'topic' },
        { page_key: 'spec', title: '规格', page_type: 'topic' },
      ],
    })
    state.api.confirmToc.mockRejectedValueOnce({ response: { data: { detail: {
      code: 'invalid_toc_shape', diagnostics: [{ code: 'wiki_toc_target_required', node_id: 'p2' }],
    } } } })
    const wrapper = shallowMount(WikiCompilePanel, {
      props: { artifactId: 'art-1', canWrite: true },
      global: { stubs: { WikiCandidateEditor: false, WikiDirectoryTree: false } },
    })
    await flush()
    const editor = wrapper.get('[data-test="wiki-candidate-editor"]')
    expect(editor.find('.directory-tree__action').exists()).toBe(false)
    expect(editor.find('[aria-label="移除待写页"]').exists()).toBe(false)
    expect(editor.get('[data-node-id="p1"]').attributes('draggable')).toBe('true')
    expect(editor.findAll('[aria-label="写入目标"]')).toHaveLength(2)
    expect(editor.find('[data-node-id="p4"] [aria-label="写入目标"]').exists()).toBe(true)
    await editor.get('[data-test="wiki-toc-confirm"]').trigger('click')
    await flush()
    expect(editor.find('[data-node-id="p2"] [aria-label="写入目标"]').exists()).toBe(true)
    expect(editor.find('[data-node-id="p1"] [aria-label="写入目标"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('保存候选后用新令牌确认，重新打开时读取已保存的目录', async () => {
    const candidate: WikiTocTree<WikiCandidateLeaf> = { format_version: 2, nodes: [
      { type: 'group', node_id: 'group', title: '运维', children: [
        { type: 'page', node_id: 'page', title: '排查', page_type: 'topic', cluster_ids: ['c1'] },
      ] },
    ] }
    const updated: WikiTocTree<WikiCandidateLeaf> = { format_version: 2, nodes: [
      { type: 'page', node_id: 'page', title: 'FAQ', page_type: 'faq', cluster_ids: ['c1', 'c2'] },
    ] }
    const initial = { state: 'awaiting_toc', batch_id: 'b1', toc_version: 1, toc_candidate: candidate }
    const saved = { batch_id: 'b1', toc_version: 2, toc_candidate: updated }
    state.api.compileStatus.mockResolvedValue(initial)
    state.api.saveWikiCandidate.mockResolvedValueOnce(saved)
    const wrapper = mountPanel()
    await flush()
    wrapper.getComponent(WikiCandidateEditor).vm.$emit('save', updated)
    await flush()
    expect(state.api.saveWikiCandidate).toHaveBeenCalledWith('art-1', { batch_id: 'b1', toc_version: 1, toc: updated })
    expect(wrapper.getComponent(WikiCandidateEditor).props('candidate')).toEqual(updated)
    wrapper.unmount()
    state.api.compileStatus.mockResolvedValue({ ...initial, ...saved })
    const refreshed = mountPanel()
    await flush()
    const editor = refreshed.getComponent(WikiCandidateEditor)
    expect(editor.props('candidate')).toEqual(updated)
    editor.vm.$emit('confirm', updated)
    await flush()
    expect(state.api.confirmToc).toHaveBeenCalledWith('art-1', { batch_id: 'b1', toc_version: 2, toc: updated }, TOKEN)
    refreshed.unmount()
  })
  it('渲染来源列表：目录 chips（空=全库）+ dirty 三态徽标 + 脏横幅', async () => {
    const wrapper = mountPanel()
    await flush()

    const rows = wrapper.findAll('[data-test="wiki-source-row"]')
    expect(rows).toHaveLength(3)
    expect(rows[0].text()).toContain('厂务知识库')
    expect(rows[0].text()).toContain('docs/net')
    expect(rows[0].text()).toContain('最新')        // dirty=false
    expect(rows[1].text()).toContain('全库')        // 空 directories
    expect(rows[1].text()).toContain('来源已变化')   // dirty=true
    expect(rows[2].text()).toContain('kb-3')        // 不可读库隐标题，回落 kb_id
    expect(rows[2].text()).toContain('库不可读')
    expect(rows[2].text()).toContain('未知')        // dirty=null

    // 任一源 dirty → 脏标记横幅（常显于编译区块上方）
    expect(wrapper.find('[data-test="wiki-dirty-banner"]').exists()).toBe(true)

    // 终态（completed）不轮询：mount 一次请求后 advance 无新请求
    await vi.advanceTimersByTimeAsync(10000)
    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)
  })

  it('全部源干净时不渲染脏横幅；无源时开始编译禁用', async () => {
    state.api.listWikiSources.mockResolvedValueOnce(
      [sourcesFixture()[0]])   // 只有干净源
    const wrapper = mountPanel()
    await flush()
    expect(wrapper.find('[data-test="wiki-dirty-banner"]').exists()).toBe(false)

    state.api.listWikiSources.mockReset().mockResolvedValue([])
    const wrapper2 = mountPanel()
    await flush()
    expect(wrapper2.text()).toContain('尚未绑定来源')
    expect(wrapper2.find('[data-test="wiki-compile-start"]').attributes('disabled')).toBeDefined()
  })

  it('添加流程：域→KB 级联（listKbs 必须传 domain）→保存带令牌→changed+重载', async () => {
    const wrapper = mountPanel()
    await flush()
    const vm = wrapper.vm as unknown as PanelVm

    // 默认域=当前域，挂载即拉 KB 列表
    expect(state.kbApi.listKbs).toHaveBeenCalledWith('plant-a')

    vm.addDomain = 'plant-b'
    await flush()
    expect(state.kbApi.listKbs).toHaveBeenLastCalledWith('plant-b')

    vm.addKbId = 'kb-9'
    vm.addDirs = ['docs/a', ' docs/b ']   // trim 归一
    await vm.saveSource()
    await flush()

    expect(state.api.upsertWikiSource).toHaveBeenCalledWith('art-1', {
      kb_id: 'kb-9',
      directories: ['docs/a', 'docs/b'],
      expected_updated_at: TOKEN,
    })
    // 绑定写 touch 制品 → 刷新令牌 + 重载列表
    expect(wrapper.emitted('changed')).toBeTruthy()
    expect(state.api.listWikiSources).toHaveBeenCalledTimes(2)
  })

  it('解绑：确认后 DELETE 随 body 令牌；取消确认不发请求', async () => {
    const wrapper = mountPanel()
    await flush()
    const vm = wrapper.vm as unknown as PanelVm

    await vm.removeSource(sourcesFixture()[0])
    await flush()
    expect(state.api.deleteWikiSource).toHaveBeenCalledWith('art-1', 'kb-1', TOKEN)
    expect(wrapper.emitted('changed')).toBeTruthy()

    state.ui.confirm.mockRejectedValueOnce('cancel')
    await vm.removeSource(sourcesFixture()[1])
    expect(state.api.deleteWikiSource).toHaveBeenCalledTimes(1)   // 取消确认不发
  })

  it('preparing：进度提示 + 取消按钮', async () => {
    state.api.compileStatus.mockResolvedValue(
      { batch_id: 'b1', state: 'preparing' } as WikiCompileStatus)
    const wrapper = mountPanel()
    await flush()

    expect(wrapper.find('[data-test="wiki-compile-preparing"]').exists()).toBe(true)
    expect(wrapper.find('[data-test="wiki-compile-preparing"]').text()).toContain('取材与聚类')
    expect(wrapper.find('[data-test="wiki-compile-cancel"]').exists()).toBe(true)
  })

  it('流程节点跟随后端阶段；旧批次无 phase 时仍展示当前大阶段', async () => {
    state.api.compileStatus.mockResolvedValue({
      batch_id: 'b1', state: 'preparing', phase: 'toc_generation',
    } as WikiCompileStatus)
    const wrapper = mountPanel()
    await flush()
    expect(wrapper.find('[data-test="wiki-compile-flow"]').exists()).toBe(true)
    expect(wrapper.find('[aria-current="step"]').text()).toContain('生成目录')
    expect(wrapper.find('[data-test="wiki-compile-flow-detail"]').text()).toContain('目录草案')

    state.api.compileStatus.mockResolvedValue({
      batch_id: 'b1', state: 'writing', phase: 'quality_check',
      progress: { batch: '2/2', pages_done: 31 },
    } as WikiCompileStatus)
    await vi.advanceTimersByTimeAsync(5000)
    await flush()
    expect(wrapper.find('[aria-current="step"]').text()).toContain('质量收尾')
    expect(wrapper.find('[data-test="wiki-compile-flow-detail"]').text()).toContain('质量')

    state.api.compileStatus.mockResolvedValue({ batch_id: 'b1', state: 'writing' } as WikiCompileStatus)
    await vi.advanceTimersByTimeAsync(5000)
    await flush()
    expect(wrapper.find('[aria-current="step"]').text()).toContain('页面写作')
  })

  it('awaiting_toc：渲染目录编辑器；确认提交编辑后 toc 并转 writing', async () => {
    const toc: WikiTocSection[] = [{
      section_title: '网络',
      page_hints: [{ title: '组网', cluster_ids: ['c1'], page_type: 'topic' }],
    }]
    state.api.compileStatus.mockResolvedValue(
      { batch_id: 'b1', state: 'awaiting_toc', toc } as WikiCompileStatus)
    const wrapper = mountPanel()
    await flush()

    const editor = wrapper.findComponent(WikiTocEditor)
    expect(editor.exists()).toBe(true)
    expect(editor.props('toc')).toEqual(toc)

    const edited: WikiTocSection[] = [{
      section_title: '网络与组网',
      page_hints: [{ title: '组网', cluster_ids: ['c1'], page_type: 'topic' }],
    }]
    editor.vm.$emit('confirm', edited)
    await flush()

    expect(state.api.confirmToc).toHaveBeenCalledWith('art-1', edited, TOKEN)
    // 确认成功 → writing 进度视图（编辑器收起）
    expect(wrapper.findComponent(WikiTocEditor).exists()).toBe(false)
    expect(wrapper.find('[data-test="wiki-compile-writing"]').exists()).toBe(true)
  })

  it('awaiting_toc 停轮询（审查 HIGH）：advance 无新请求——编辑半程不被清', async () => {
    const toc: WikiTocSection[] = [{
      section_title: '网络',
      page_hints: [{ title: '组网', cluster_ids: ['c1'], page_type: 'topic' }],
    }]
    state.api.compileStatus.mockResolvedValue(
      { batch_id: 'b1', state: 'awaiting_toc', toc } as WikiCompileStatus)
    const wrapper = mountPanel()
    await flush()

    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)   // mount 首拉
    expect(wrapper.findComponent(WikiTocEditor).exists()).toBe(true)

    // 该态服务端在等用户输入——轮询已停，advance 15s 不发请求
    await vi.advanceTimersByTimeAsync(15000)
    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)
    // 编辑器仍在（若仍轮询，每轮新 toc 引用会重置 sections 清空编辑）
    expect(wrapper.findComponent(WikiTocEditor).exists()).toBe(true)
  })

  it('制品切换：目标制品在飞（writing）时重启已停定时器（审查 MEDIUM）', async () => {
    // 制品 A：终态 → 定时器停
    state.api.compileStatus.mockResolvedValue(
      { batch_id: 'bA', state: 'completed', stats: {}, conflicts: [] } as WikiCompileStatus)
    const wrapper = mountPanel(true, 'art-1')
    await flush()
    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(10000)
    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)   // A 终态停轮询

    // 切到制品 B（在飞 writing）→ 重取落态重启轮询
    state.api.compileStatus.mockReset().mockResolvedValue(
      { batch_id: 'bB', state: 'writing', progress: { batch: '1/2', pages_done: 3 } } as WikiCompileStatus)
    await wrapper.setProps({ artifactId: 'art-2' })
    await flush()
    expect(state.api.compileStatus).toHaveBeenLastCalledWith('art-2')

    await vi.advanceTimersByTimeAsync(5000)
    expect(state.api.compileStatus.mock.calls.length).toBeGreaterThanOrEqual(2)
    expect(state.api.compileStatus).toHaveBeenLastCalledWith('art-2')   // 轮询已复活
  })

  it('writing：进度（批次/页数）+ 取消随令牌', async () => {
    state.api.compileStatus.mockResolvedValue({
      batch_id: 'b1', state: 'writing',
      progress: { batch: '2/8', pages_done: 40 },
    } as WikiCompileStatus)
    const wrapper = mountPanel()
    await flush()
    const vm = wrapper.vm as unknown as PanelVm

    const progress = wrapper.find('[data-test="wiki-compile-writing-progress"]')
    expect(progress.exists()).toBe(true)
    expect(progress.text()).toContain('2/8')
    expect(progress.text()).toContain('40')

    await vm.cancelCompile()
    await flush()
    expect(state.api.cancelCompile).toHaveBeenCalledWith('art-1', TOKEN)
    // 取消 → cancelled 终态：emit changed（writing 已推进令牌）
    expect(wrapper.emitted('changed')).toBeTruthy()
    expect(wrapper.find('[data-test="wiki-compile-writing"]').exists()).toBe(false)
  })

  it('终态即停轮询并 emit changed（M4：编译推进乐观锁令牌须刷新）', async () => {
    state.api.compileStatus.mockResolvedValue({
      batch_id: 'b1', state: 'writing', progress: { batch: '1/2', pages_done: 5 },
    } as WikiCompileStatus)
    const wrapper = mountPanel()
    await flush()
    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)   // mount 首拉

    state.api.compileStatus.mockResolvedValue({
      batch_id: 'b1', state: 'completed',
      stats: { pages_written: 50 }, conflicts: [],
    } as WikiCompileStatus)
    await vi.advanceTimersByTimeAsync(5000)   // 轮询观测到终态
    await flush()
    expect(state.api.compileStatus).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('changed')).toBeTruthy()

    // 终态后 interval 已清——再 advance 不发请求
    await vi.advanceTimersByTimeAsync(20000)
    expect(state.api.compileStatus).toHaveBeenCalledTimes(2)
  })

  it('卸载清定时器：unmount 后 advance 无在飞请求', async () => {
    state.api.compileStatus.mockResolvedValue(
      { batch_id: 'b1', state: 'writing' } as WikiCompileStatus)
    const wrapper = mountPanel()
    await flush()
    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)

    wrapper.unmount()
    await vi.advanceTimersByTimeAsync(15000)
    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)
  })

  it('终态视图：上轮报告子组件挂载（stats/conflicts 渲染见 WikiCompileReport 套）+ 可重编译', async () => {
    state.api.compileStatus.mockResolvedValue({
      batch_id: 'b1', state: 'completed',
      stats: { pages_written: 50 }, conflicts: [],
    } as WikiCompileStatus)
    const wrapper = mountPanel()
    await flush()

    const report = wrapper.findComponent(WikiCompileReport)
    expect(report.exists()).toBe(true)
    expect(report.props('status')).toMatchObject({ state: 'completed' })
    expect(wrapper.get('[data-test="wiki-compile-flow-detail"]').text()).toBe('编译完成')
    // 终态仍可重编译
    expect(wrapper.find('[data-test="wiki-compile-start"]').attributes('disabled')).toBeUndefined()
  })

  it('failed：上轮报告携带失败态 + 提示文案', async () => {
    state.api.compileStatus.mockResolvedValue({
      batch_id: 'b1', state: 'failed', error: 'writing_failed:TimeoutError',
      stats: {}, conflicts: [],
    } as WikiCompileStatus)
    const wrapper = mountPanel()
    await flush()

    expect(wrapper.findComponent(WikiCompileReport).props('status'))
      .toMatchObject({ state: 'failed' })
    expect(wrapper.get('[data-test="wiki-compile-flow-detail"]').text()).toContain('编译失败')
  })

  it('canWrite=false：不拉编译状态（design-only）、无任何写入口', async () => {
    const wrapper = mountPanel(false)
    await flush()

    // 来源列表 viewer 可读；编译状态 design-only 不拉
    expect(state.api.listWikiSources).toHaveBeenCalledWith('art-1')
    expect(state.api.compileStatus).not.toHaveBeenCalled()

    expect(wrapper.find('[data-test="wiki-compile-start"]').exists()).toBe(false)
    expect(wrapper.find('[data-test="wiki-source-form"]').exists()).toBe(false)
    expect(wrapper.findAll('[data-test="wiki-source-delete"]')).toHaveLength(0)
    expect(wrapper.findAll('[data-test="wiki-compile-cancel"]')).toHaveLength(0)

    // 卸载也无请求（轮询 gate 含 canWrite）
    await vi.advanceTimersByTimeAsync(10000)
    expect(state.api.compileStatus).not.toHaveBeenCalled()
  })

  it('切换制品：重置并按新 artifactId 重取', async () => {
    const wrapper = mountPanel()
    await flush()

    await wrapper.setProps({ artifactId: 'art-2' })
    await flush()
    expect(state.api.listWikiSources).toHaveBeenLastCalledWith('art-2')
    expect(state.api.compileStatus).toHaveBeenLastCalledWith('art-2')
  })

  it('切换制品竞态：旧制品迟到响应不落地（审查 I-1）', async () => {
    // A 的首拉悬挂（慢响应）→ 切 B（B 落 completed）→ A 迟到响应到达
    let resolveA!: (value: WikiCompileStatus) => void
    state.api.compileStatus.mockImplementationOnce(
      () => new Promise<WikiCompileStatus>(resolve => { resolveA = resolve }))
    state.api.compileStatus.mockResolvedValue(
      { batch_id: 'bB', state: 'completed', stats: {}, conflicts: [] } as WikiCompileStatus)
    const wrapper = mountPanel(true, 'art-1')
    await flush()

    await wrapper.setProps({ artifactId: 'art-2' })
    await flush()
    expect(wrapper.get('[data-test="wiki-compile-flow-detail"]').text()).toBe('编译完成')

    // A 的迟到响应（awaiting_toc 带 toc）不得把 B 页面拉回目录确认态
    resolveA({
      batch_id: 'bA', state: 'awaiting_toc',
      toc: [{ section_title: 'A 节', page_hints: [{ title: 'A 页', cluster_ids: [], page_type: 'topic' }] }],
    } as WikiCompileStatus)
    await flush()
    expect(wrapper.findComponent(WikiTocEditor).exists()).toBe(false)
    expect(wrapper.get('[data-test="wiki-compile-flow-detail"]').text()).toBe('编译完成')
  })

  it('compile_not_found → idle 映射：无错误提示、空转 interval 已拆（I-2/Minor#4）', async () => {
    state.api.compileStatus.mockRejectedValue(
      { response: { status: 404, data: { detail: { code: 'compile_not_found' } } } })
    const wrapper = mountPanel()
    await flush()

    expect(wrapper.find('[data-test="wiki-compile-start"]').exists()).toBe(true)
    expect(wrapper.get('[data-test="wiki-directory-stage"]').text()).toContain('聚类完成后')
    expect(state.ui.error).not.toHaveBeenCalled()   // 404 不是错误
    await vi.advanceTimersByTimeAsync(10000)
    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)   // mount 首拉后无新请求
  })

  it('轮询失败（非 404）：单次错误提示 + 停轮询不刷屏（I-2）', async () => {
    state.api.compileStatus.mockRejectedValue(
      { response: { status: 500, data: { detail: { code: 'internal', message: '后端异常' } } } })
    mountPanel()
    await flush()

    expect(state.ui.error).toHaveBeenCalledTimes(1)
    expect(state.ui.error).toHaveBeenCalledWith(expect.stringContaining('获取编译进度失败'))
    await vi.advanceTimersByTimeAsync(10000)
    expect(state.api.compileStatus).toHaveBeenCalledTimes(1)   // 停轮询后不再发
    expect(state.ui.error).toHaveBeenCalledTimes(1)           // 提示不重复
  })

  it('写操作 stale_artifact：提示刷新 + emit changed（I-2）', async () => {
    state.api.upsertWikiSource.mockRejectedValue(
      { response: { status: 409, data: { detail: { code: 'stale_artifact' } } } })
    const wrapper = mountPanel()
    await flush()
    const vm = wrapper.vm as unknown as PanelVm
    vm.addKbId = 'kb-9'

    await vm.saveSource()
    await flush()
    expect(state.ui.error).toHaveBeenCalledWith('制品已被他人修改，已刷新最新状态')
    expect(wrapper.emitted('changed')).toBeTruthy()
  })
})

describe('WikiCandidateEditor', () => {
  it('只在弹窗显示素材簇，取消保留原选项，确认后更新当前页的多选', async () => {
    const page: WikiCandidateLeaf = {
      type: 'page', node_id: 'p1', title: '电源模块', page_type: 'topic', cluster_ids: ['c1'],
    }
    const wrapper = shallowMount(WikiCandidateEditor, {
      props: {
        candidate: { format_version: 2, nodes: [page] },
        clusters: [
          { cluster_id: 'c1', label: '供电配置', members: 7 },
          { cluster_id: 'c2', label: '指示灯与告警', members: 9 },
        ],
        pageTypes: ['topic'], typeLabels: { topic: '主题页' }, canWrite: true, busy: false,
      },
      global: { stubs: {
        WikiDirectoryTree: false,
        ElCheckboxGroup: { name: 'ElCheckboxGroup', props: ['modelValue'], template: '<div><slot /></div>' },
      } },
    })
    const picker = '[data-test="wiki-pick-clusters"]'
    const checkboxes = () => wrapper.getComponent({ name: 'ElCheckboxGroup' })
    expect(wrapper.get(picker).text()).toBe('选择素材簇')
    expect(wrapper.text()).not.toContain('供电配置')

    await wrapper.get(picker).trigger('click')
    expect(checkboxes().text()).toContain('指示灯与告警')
    expect(checkboxes().props('modelValue')).toEqual(['c1'])
    checkboxes().vm.$emit('update:modelValue', ['c1', 'c2'])
    await wrapper.findAll('button').find(button => button.text() === '取消')!.trigger('click')

    await wrapper.get(picker).trigger('click')
    expect(checkboxes().props('modelValue')).toEqual(['c1'])
    checkboxes().vm.$emit('update:modelValue', ['c1', 'c2'])
    await wrapper.get('[data-test="wiki-apply-clusters"]').trigger('click')
    expect(wrapper.get(picker).text()).toBe('选择素材簇')
    expect(wrapper.text()).not.toContain('指示灯与告警')
    await wrapper.get('[data-test="wiki-candidate-save"]').trigger('click')
    expect(wrapper.emitted('save')).toEqual([[{
      format_version: 2, nodes: [{ ...page, cluster_ids: ['c1', 'c2'] }],
    }]])
    wrapper.unmount()
  })
})

describe('WikiCompileSettingsDialog', () => {
  it.each([
    ['start', ['聚类']],
    ['recluster', ['聚类']],
    ['generate-toc', ['目录']],
    ['regenerate-toc', ['目录']],
    ['adjust-writing', ['正文写作', '系统专页']],
    ['rewrite', ['正文写作', '系统专页']],
  ] as const)('在 %s 只显示对应阶段的参数', (mode, groups) => {
    const wrapper = shallowMount(WikiCompileSettingsDialog, {
      props: { mode, settings: COMPILE_SETTINGS, busy: false },
      global: { stubs: { ElInputNumber: true } },
    })
    expect(wrapper.findAll('legend').map(legend => legend.text())).toEqual(groups)
    wrapper.unmount()
  })
})

describe('WikiTocEditor', () => {
  function mountEditor(toc: WikiTocSection[], canWrite = true): VueWrapper {
    return shallowMount(WikiTocEditor, { props: { toc, canWrite } })
  }

  const smallToc: WikiTocSection[] = [
    {
      section_title: '网络',
      page_hints: [
        { title: '组网', cluster_ids: ['c1'], page_type: 'topic' },
        { title: '交换', cluster_ids: ['c2'], page_type: 'topic' },
      ],
    },
    {
      section_title: '运维',
      page_hints: [{ title: '巡检', cluster_ids: ['c3'], page_type: 'topic' }],
    },
  ]

  it('勾选排除 + 改标题 → 提交 payload 只含纳入页（形状对齐后端）', async () => {
    const wrapper = mountEditor(smallToc)
    await flush()
    const vm = wrapper.vm as unknown as TocVm

    expect(vm.pageCount).toBe(3)
    vm.sections[0].section_title = '网络与组网'
    vm.sections[0].page_hints[1].included = false   // 排除「交换」
    vm.sections[1].page_hints[0].title = '例行巡检'
    vm.confirm()

    expect(wrapper.emitted('confirm')).toEqual([[[
      {
        section_title: '网络与组网',
        page_hints: [{ title: '组网', cluster_ids: ['c1'], page_type: 'topic' }],
      },
      {
        section_title: '运维',
        page_hints: [{ title: '例行巡检', cluster_ids: ['c3'], page_type: 'topic' }],
      },
    ]]])
  })

  it('同内容新引用不重置编辑；目录内容真变才重置（审查 HIGH 双保险）', async () => {
    const wrapper = mountEditor(smallToc)
    await flush()
    const vm = wrapper.vm as unknown as TocVm
    vm.sections[0].section_title = '改过的节'
    vm.sections[0].page_hints[1].included = false

    // 父级以同内容新引用回传（重渲染/重复 status 响应）——编辑保留
    await wrapper.setProps({ toc: JSON.parse(JSON.stringify(smallToc)) as WikiTocSection[] })
    await flush()
    expect(vm.sections[0].section_title).toBe('改过的节')
    expect(vm.sections[0].page_hints[1].included).toBe(false)

    // 服务端目录真变（新一轮 awaiting_toc）——以服务端为准重置
    const changed: WikiTocSection[] = [{
      section_title: '新节',
      page_hints: [{ title: '新页', cluster_ids: ['c9'], page_type: 'topic' }],
    }]
    await wrapper.setProps({ toc: changed })
    await flush()
    expect(vm.sections).toHaveLength(1)
    expect(vm.sections[0].section_title).toBe('新节')
    expect(vm.sections[0].page_hints[0].title).toBe('新页')
  })

  it('>200 页：实时计数 + 禁用提交（后端 422 too_many_pages 前移拦截）', async () => {
    const hints = Array.from({ length: 201 }, (_, i) => ({
      title: `页${i}`, cluster_ids: ['c'], page_type: 'topic',
    }))
    const wrapper = mountEditor([{ section_title: '大节', page_hints: hints }])
    await flush()
    const vm = wrapper.vm as unknown as TocVm

    expect(vm.pageCount).toBe(201)
    expect(vm.canConfirm).toBe(false)
    expect(wrapper.find('[data-test="wiki-toc-over"]').exists()).toBe(true)
    expect(wrapper.find('[data-test="wiki-toc-confirm"]').attributes('disabled')).toBeDefined()
    vm.confirm()
    expect(wrapper.emitted('confirm')).toBeFalsy()   // 禁用时 confirm 不发

    // 勾掉一页 → 200 页恢复可提交
    vm.sections[0].page_hints[0].included = false
    await flush()
    expect(vm.canConfirm).toBe(true)
  })

  it('全取消（零页）禁用提交；canWrite=false 无确认/放弃按钮', async () => {
    const wrapper = mountEditor(smallToc)
    await flush()
    const vm = wrapper.vm as unknown as TocVm
    vm.sections.forEach(s => s.page_hints.forEach(h => { h.included = false }))
    await flush()
    expect(vm.canConfirm).toBe(false)
    expect(wrapper.find('[data-test="wiki-toc-confirm"]').attributes('disabled')).toBeDefined()

    const roWrapper = mountEditor(smallToc, false)
    await flush()
    expect(roWrapper.find('[data-test="wiki-toc-confirm"]').exists()).toBe(false)
    expect(roWrapper.find('[data-test="wiki-toc-cancel"]').exists()).toBe(false)
  })
})

describe('WikiCompileReport', () => {
  function mountReport(status: WikiCompileStatus): VueWrapper {
    return shallowMount(WikiCompileReport, { props: { status } })
  }

  it('completed：stats 表格（缺失键不渲染）+ conflicts 明细', async () => {
    const wrapper = mountReport({
      batch_id: 'b1', state: 'completed',
      stats: {
        pages_written: 50, unit_count: 900, cluster_count: 40, embedded_ratio: 0.87,
        failed_pages: 2, broken_links: 3, dangling_pages: 1,
        contradiction_pages: 1, open_question_pages: 2, glossary_pages: 6,
        conflicts_n: 1,
      },
      conflicts: [{ page_key: '组网', manual_title: '人工组网', machine_title: '机器组网' }],
    })
    await flush()

    const report = wrapper.find('[data-test="wiki-compile-report"]')
    expect(report.exists()).toBe(true)
    expect(report.text()).toContain('写入页数')
    expect(report.text()).toContain('50')
    expect(report.text()).toContain('取材单元')
    expect(report.text()).toContain('900')
    expect(report.text()).toContain('向量覆盖率')   // Minor#6：12 键齐
    expect(report.text()).toContain('0.87')
    expect(report.text()).toContain('断链')
    expect(report.text()).toContain('悬空引用页')
    // 端点未带的键（dropped_pages）不渲染该行
    expect(report.text()).not.toContain('超限截断页')

    const conflicts = wrapper.find('[data-test="wiki-compile-conflicts"]')
    expect(conflicts.exists()).toBe(true)
    expect(conflicts.text()).toContain('组网')
    expect(conflicts.text()).toContain('人工组网')
    expect(conflicts.text()).toContain('机器组网')

    // completed 态无失败文案
    expect(wrapper.find('[data-test="wiki-compile-error"]').exists()).toBe(false)
  })

  it('failed：展示失败原因文案；无冲突时不渲染冲突块', async () => {
    const wrapper = mountReport({
      batch_id: 'b1', state: 'failed',
      error: 'writing_failed:TimeoutError', stats: {}, conflicts: [],
    })
    await flush()

    expect(wrapper.find('[data-test="wiki-compile-error"]').text())
      .toContain('writing_failed:TimeoutError')
    expect(wrapper.find('[data-test="wiki-compile-conflicts"]').exists()).toBe(false)
  })

  it('没有可用切片时显示中文失败原因', () => {
    const wrapper = mountReport({ batch_id: 'b1', state: 'failed', error: 'no_units' })
    expect(wrapper.get('[data-test="wiki-compile-error"]').text()).toContain('绑定范围内没有可用切片')
    wrapper.unmount()
  })
})
