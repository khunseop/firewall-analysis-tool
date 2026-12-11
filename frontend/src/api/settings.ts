import { apiClient, downloadBlob, filenameFromDisposition } from './client'
import type { ExceptionItem } from '@/components/pages/settings/ExceptionTable'

export interface Setting {
  key: string
  value: string
  description: string | null
}

export const getSettings = async (): Promise<Setting[]> => {
  const res = await apiClient.get<Setting[]>('/settings')
  return res.data
}

export const getSetting = async (key: string): Promise<Setting> => {
  const res = await apiClient.get<Setting>(`/settings/${key}`)
  return res.data
}

export const updateSetting = async (key: string, value: string, description?: string): Promise<Setting> => {
  const res = await apiClient.put<Setting>(`/settings/${key}`, { value, description })
  return res.data
}

export type DwConfig = Record<string, unknown>

export interface DwConfigError { path: string; message: string }

export interface DwConfigState {
  /** ok: 정상 / missing: 저장된 값이 없어 기본값 / corrupt: 저장값을 읽을 수 없어 실행이 멈춤(config는 기본값) */
  status: 'ok' | 'missing' | 'corrupt'
  config: DwConfig
  error: string | null
  /** 저장은 되지만 파이프라인이 기대대로 동작하지 않을 설정 */
  warnings: string[]
}

export interface DwConfigVersion {
  version: number
  saved_at: string
  saved_by: string
  /** 바뀐 최상위 설정 키 */
  summary: string[]
  restored_from: number | null
}

export interface DwConfigVersionDetail extends DwConfigVersion {
  config: DwConfig
  /** 이 버전과 현재 설정이 다른 경로 */
  changed_paths: string[]
}

export interface DwParsingTestResult {
  result: Record<string, string | null> | null
  errors: DwConfigError[]
}

export const getDeletionWorkflowConfig = async (): Promise<DwConfigState> => {
  const res = await apiClient.get<DwConfigState>('/settings/deletion-workflow/config')
  return res.data
}

/** 검증에 걸리면 ApiError(status 422, detail `{message, errors}`)를 던진다 */
export const updateDeletionWorkflowConfig = async (config: DwConfig): Promise<DwConfigVersion> => {
  const res = await apiClient.put<DwConfigVersion>('/settings/deletion-workflow/config', { config })
  return res.data
}

export const getDeletionWorkflowConfigHistory = async (): Promise<DwConfigVersion[]> => {
  const res = await apiClient.get<DwConfigVersion[]>('/settings/deletion-workflow/config/history')
  return res.data
}

export const getDeletionWorkflowConfigVersion = async (version: number): Promise<DwConfigVersionDetail> => {
  const res = await apiClient.get<DwConfigVersionDetail>(`/settings/deletion-workflow/config/history/${version}`)
  return res.data
}

export const restoreDeletionWorkflowConfigVersion = async (version: number): Promise<DwConfigVersion> => {
  const res = await apiClient.post<DwConfigVersion>(`/settings/deletion-workflow/config/history/${version}/restore`)
  return res.data
}

export const testDeletionWorkflowParsing = async (
  requestParsing: Record<string, unknown>, ruleName: string, description: string,
): Promise<DwParsingTestResult> => {
  const res = await apiClient.post<DwParsingTestResult>('/settings/deletion-workflow/test-parsing', {
    request_parsing: requestParsing, rule_name: ruleName, description,
  })
  return res.data
}

export const exportDeletionWorkflowConfig = async (): Promise<{ blob: Blob; filename: string }> => {
  const res = await apiClient.get('/settings/deletion-workflow/config/export', { responseType: 'blob' })
  const disposition = res.headers['content-disposition'] ?? ''
  const filename = filenameFromDisposition(disposition, 'deletion_workflow_config.json')
  return { blob: res.data as Blob, filename }
}

export const importDeletionWorkflowConfig = async (file: File): Promise<void> => {
  const form = new FormData()
  form.append('file', file)
  await apiClient.post('/settings/deletion-workflow/config/import', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}

export const parseYamlToJson = async (yamlText: string): Promise<unknown> => {
  const res = await apiClient.post<{ data: unknown }>('/settings/deletion-workflow/parse-yaml', yamlText, {
    headers: { 'Content-Type': 'text/plain; charset=utf-8' },
  })
  return res.data.data
}

export type ExceptionCategory = 'request_ids' | 'static_list'

export const downloadExceptionExcelTemplate = async (category: ExceptionCategory): Promise<void> => {
  await downloadBlob(`/api/v1/settings/deletion-workflow/exceptions/${category}/excel-template`, `${category}_template.xlsx`)
}

export const importExceptionExcel = async (category: ExceptionCategory, file: File): Promise<ExceptionItem[]> => {
  const form = new FormData()
  form.append('file', file)
  const res = await apiClient.post<ExceptionItem[]>(`/settings/deletion-workflow/exceptions/${category}/excel-import`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return res.data
}
