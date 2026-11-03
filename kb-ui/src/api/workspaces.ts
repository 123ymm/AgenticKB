import { createProxyClient } from '@/api/proxyClient'

const client = createProxyClient('mining', { includeDomainQuery: false })

export interface WorkspaceDelivery {
  artifact_id?: string
  already_delivered?: boolean
  columns?: WorkspaceColumn[]
  rows?: WorkspaceInputRow[]
  row_count?: number
  owner_user_id?: string
  warnings?: string[]
}
export async function deliverWorkspaceResult(workspaceId: string, tableId: string, title: string, preview: boolean): Promise<WorkspaceDelivery> {
  return (await client.post(`/api/workspaces/${workspaceId}/input-tables/${tableId}/deliver`, { title, preview })).data
}

export interface WorkspaceStep {
  step_id: string; title: string; operator: string; config: Record<string, any>
  version: number; input_table_id: string | null; parent_step_id: string | null
  latest_table_id: string | null; state: string
  latest_outputs?: Record<string, { table_id: string; name: string }>
}
export async function listWorkspaceSteps(id: string): Promise<WorkspaceStep[]> {
  return (await client.get(`/api/workspaces/${id}/steps`)).data.items
}
export async function saveWorkspaceStep(id: string, body: Record<string, unknown>, stepId?: string): Promise<WorkspaceStep> {
  return (await (stepId ? client.patch(`/api/workspaces/${id}/steps/${stepId}`, body)
    : client.post(`/api/workspaces/${id}/steps`, body))).data
}
export async function executeWorkspaceStep(id: string, stepId: string, preview = false) {
  return (await client.post(`/api/workspaces/${id}/steps/${stepId}/execute`, null, { params: { preview } })).data
}
export async function workspaceStepRuns(id: string, stepId: string) {
  return (await client.get(`/api/workspaces/${id}/steps/${stepId}/runs`)).data.items
}

export interface WorkspaceExecution {
  execution_id: string; target_step_id: string; target_title: string; mode: 'update' | 'rerun'
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
  next_step: number; total_steps: number; completed_batches: number; attempts: number
  cancel_requested: boolean; error?: string; created_at: string
  outputs?: Record<string, { table_id: string; name: string }>
}
export async function listWorkspaceExecutions(id: string): Promise<WorkspaceExecution[]> {
  return (await client.get(`/api/workspaces/${id}/executions`)).data.items
}
export async function submitWorkspaceExecution(id: string, stepId: string, mode: 'update' | 'rerun', key: string) {
  return (await client.post(`/api/workspaces/${id}/executions`, { step_id: stepId, mode, idempotency_key: key })).data
}
export async function controlWorkspaceExecution(id: string, executionId: string, action: 'cancel' | 'retry') {
  return (await client.post(`/api/workspaces/${id}/executions/${executionId}/${action}`)).data
}

export interface Workspace {
  workspace_id: string
  domain_id: string
  title: string
  description: string
  owner_user_id: string
  status: 'active' | 'archived'
  version: number
}

export interface WorkspaceColumn {
  column_id: string
  name: string
  type: 'text' | 'number' | 'bool' | 'date'
}

export interface WorkspaceInputRow {
  row_id?: string
  ordinal?: number
  source_row: number
  data: Record<string, unknown>
}

export interface WorkspaceUpload {
  upload_id: string
  file_name: string
  sheets_json: string[]
  expires_at: string
}

export interface WorkspacePreview {
  sample_size?: number
  input_total?: number
  available_columns?: WorkspaceColumn[]
  outputs?: (WorkspacePreview & { key: string; name: string })[]
  columns: WorkspaceColumn[]
  rows: WorkspaceInputRow[]
  row_count: number
  warnings: string[]
}

export interface WorkspaceInputTable {
  restricted?: boolean
  table_id: string
  upload_id: string | null
  title: string
  file_name?: string
  sheet_name: string
  header_row: number
  schema_json: WorkspaceColumn[]
  warnings_json: string[]
  row_count: number
  created_at: string
  source_kind?: 'excel' | 'kb'
  source_ref?: Record<string, unknown>
}

export interface WorkspaceIssue {
  issue_key: string; kind: string; status: string; message: string
  source_row?: number; ordinal?: number; column_id?: string; note?: string; step_id?: string
}
export interface WorkspaceReview {
  review_id: string; kind: string; action: string; note: string; created_by: string; created_at: string
  detail: Record<string, any>
}
export interface WorkspaceIssueReport {
  items: WorkspaceIssue[]; total: number; open_count?: number; restricted: boolean
  counts: Record<string, number>; reviews: WorkspaceReview[]
}
export interface WorkspaceLineage {
  nodes: { table_id: string; title?: string; source_row: number; operator?: string; broken?: boolean; message?: string }[]
  origins: { table_id: string; source_row: number; kind: string; file_name?: string; sheet_name: string; document_id?: string; document_name?: string; columns: WorkspaceColumn[]; data: Record<string, unknown> }[]
  corrections: WorkspaceReview[]; evidence: { field: string; text: unknown }[]
}
export async function inspectWorkspaceTable(id: string, table: string, keys: string[], offset = 0): Promise<WorkspaceIssueReport> {
  const params = new URLSearchParams({ offset: String(offset), limit: '100' })
  keys.forEach(k => params.append('key_fields', k))
  return (await client.get(`/api/workspaces/${id}/input-tables/${table}/issues?${params}`)).data
}
export async function getWorkspaceLineage(id: string, table: string, row: number): Promise<WorkspaceLineage> {
  return (await client.get(`/api/workspaces/${id}/input-tables/${table}/rows/${row}/lineage`)).data
}
export async function reviewWorkspaceIssue(id: string, table: string, body: { issue_key: string; action: string; note: string; key_fields: string[] }) {
  return (await client.post(`/api/workspaces/${id}/input-tables/${table}/reviews`, body)).data
}

export async function getWorkspace(workspaceId: string): Promise<Workspace> {
  return (await client.get(`/api/workspaces/${workspaceId}`)).data
}

export async function listWorkspaceTables(workspaceId: string): Promise<WorkspaceInputTable[]> {
  const items: WorkspaceInputTable[] = []
  while (true) {
    const page = (await client.get(`/api/workspaces/${workspaceId}/input-tables`, { params: { offset: items.length, limit: 100 } })).data
    items.push(...page.items)
    if (!page.items.length || items.length >= page.total) return items
  }
}

export async function getWorkspaceTable(workspaceId: string, tableId: string): Promise<WorkspaceInputTable> {
  return (await client.get(`/api/workspaces/${workspaceId}/input-tables/${tableId}`)).data
}

export async function listWorkspaceTableRows(
  workspaceId: string,
  tableId: string,
  offset = 0,
  limit = 100,
): Promise<{ items: WorkspaceInputRow[]; total: number }> {
  return (await client.get(`/api/workspaces/${workspaceId}/input-tables/${tableId}/rows`, {
    params: { offset, limit },
  })).data
}

export async function uploadWorkspaceExcel(workspaceId: string, file: File): Promise<WorkspaceUpload> {
  const form = new FormData()
  form.append('file', file)
  return (await client.post(`/api/workspaces/${workspaceId}/inputs/excel/uploads`, form)).data
}

export async function previewWorkspaceExcel(
  workspaceId: string,
  uploadId: string,
  sheet: string,
  headerRow: number,
): Promise<WorkspacePreview> {
  return (await client.post(
    `/api/workspaces/${workspaceId}/inputs/excel/uploads/${uploadId}/preview`,
    { sheet, header_row: headerRow },
  )).data
}

export async function confirmWorkspaceExcel(
  workspaceId: string,
  uploadId: string,
  body: {
    sheet: string
    header_row: number
    title: string
    column_names: string[] | null
    idempotency_key: string
  },
): Promise<WorkspaceInputTable> {
  return (await client.post(
    `/api/workspaces/${workspaceId}/inputs/excel/uploads/${uploadId}/confirm`,
    body,
  )).data
}

export async function processWorkspaceTable(workspaceId: string, tableId: string, body: Record<string, unknown>): Promise<WorkspacePreview | WorkspaceInputTable> {
  return (await client.post(`/api/workspaces/${workspaceId}/input-tables/${tableId}/process`, body)).data
}

export async function rerunWorkspaceChain(workspaceId: string, tableId: string, key: string): Promise<WorkspaceInputTable> {
  return (await client.post(`/api/workspaces/${workspaceId}/input-tables/${tableId}/rerun`, { idempotency_key: key })).data
}

export async function removeWorkspaceTable(workspaceId: string, tableId: string): Promise<void> {
  await client.delete(`/api/workspaces/${workspaceId}/input-tables/${tableId}`)
}

export interface WorkspaceKbSummary {
  id: string
  name: string
  document_count: number
  my_role?: string
}

export interface WorkspaceKbFolder {
  id: string
  name: string
  path: string
  parent_id: string | null
}

export interface WorkspaceKbDocument {
  id: string
  document_name: string
  directory_path?: string | null
  document_type?: string | null
  status?: string
  file_size?: number | null
}

export async function listWorkspaceKbs(workspaceId: string): Promise<WorkspaceKbSummary[]> {
  return (await client.get(`/api/workspaces/${workspaceId}/inputs/kb/catalog`)).data.items
}

export async function listWorkspaceKbFolders(workspaceId: string, kbId: string): Promise<WorkspaceKbFolder[]> {
  return (await client.get(`/api/workspaces/${workspaceId}/inputs/kb/${kbId}/folders`)).data.items
}

export async function listWorkspaceKbDocuments(
  workspaceId: string, kbId: string, folderId?: string,
): Promise<WorkspaceKbDocument[]> {
  return (await client.get(`/api/workspaces/${workspaceId}/inputs/kb/${kbId}/documents`, {
    params: folderId ? { folder_id: folderId } : undefined,
  })).data.items
}

export async function previewWorkspaceKb(
  workspaceId: string, kbId: string, documentIds: string[],
): Promise<WorkspacePreview> {
  return (await client.post(`/api/workspaces/${workspaceId}/inputs/kb/preview`, {
    kb_id: kbId, document_ids: documentIds,
  })).data
}

export async function confirmWorkspaceKb(
  workspaceId: string,
  body: { kb_id: string; folder_id: string | null; document_ids: string[]; title: string; idempotency_key: string },
): Promise<WorkspaceInputTable> {
  return (await client.post(`/api/workspaces/${workspaceId}/inputs/kb/confirm`, body)).data
}
