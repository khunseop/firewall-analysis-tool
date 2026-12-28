import { apiClient, downloadBlob } from './client'

/** 열 짝짓기 — 키는 백엔드 ColumnMapping 필드명. 값은 CSV 열 이름(없으면 null) */
export interface ColumnMapping {
  src_ip: string | null
  dst_ip: string | null
  protocol: string | null
  dst_port: string | null
  src_zone: string | null
  dst_zone: string | null
  application: string | null
  time: string | null
}

/** 정책당 객체 한도·최대 분할·자동 넓히기·서비스 한도·C클래스 단위 (서버 범위: 2~100000 / 1~20 / - / 1~1000 / -) */
export interface Limits {
  max_objects: number
  max_split: number
  auto_widen: boolean
  max_services: number
  class_c: boolean
}

export const DEFAULT_LIMITS: Limits = { max_objects: 500, max_split: 5, auto_widen: true, max_services: 60, class_c: true }

export interface WidePolicyConfig {
  policy_id?: number
  mapping?: ColumnMapping
  log_period?: string
  limits?: Partial<Limits>
  /** 증분 분석용 기존 분석정책 id(seq 순). 없으면 일반 분석 */
  existing_policy_ids?: number[]
}

export interface WidePolicyProject {
  config: WidePolicyConfig
  csv: { filename: string; size: number } | null
  header: string[] | null
  has_result: boolean
  running_task_id: number | null
  vendor: string | null
  device_name: string | null
  policy_missing: boolean
  /** 저장된 대상 정책의 범위 요약(PUT target 응답과 같음). 정책이 없거나 사라졌으면 null */
  target: TargetScope | null
  /** 증분 분석: 선택한 기존 분석정책(장비에 남아 있는 것만) */
  existing: WidePolicyPolicy[]
  /** 선택했던 기존 분석정책 중 장비에서 사라진 것이 있음 */
  existing_missing: boolean
  /** CSV 머리줄로 추정한 열 짝짓기. CSV가 없으면 null */
  guess: ColumnMapping | null
}

export interface WidePolicyPolicy {
  id: number
  rule_name: string
  seq: number | null
  source: string | null
  destination: string | null
  service: string | null
  application: string | null
}

export interface TargetScope {
  rule_name: string
  /** NGF 정책 ID. 다른 벤더는 null */
  rule_id: string | null
  unknown_tokens: string[]
  app_default: boolean
  applications: string[] | null
  zones_checked: boolean
}

export interface CsvUploadResult {
  filename: string
  size: number
  header: string[]
  rows: string[][]
  guess: ColumnMapping
}

export interface WidePolicyCandidate {
  key: string
  name: string
  group: string
  from_zone: string
  to_zone: string
  sources: string[]
  destinations: string[]
  services: string[]
  applications: string[]
  flow_count: number
  src_before: number
  dst_before: number
  widened: boolean
  /** 주소 축약 단계: 32 = 단일 IP, 24, 23..16 */
  prefix?: number
  /** 분할 번호(1부터)와 전체 분할 수 (이 기능 이전에 저장된 결과에는 없을 수 있음) */
  part?: number
  parts?: number
  over_limit?: boolean
  /** 기존 광대역 정책 대비 열리는 출발지×목적지 쌍 비율(0~1) */
  coverage?: number | null
  services_widened?: boolean
  base_policy: string
}

export interface WidePolicyResult {
  summary: {
    total_rows: number
    unique_flows: number
    in_scope: number
    out_of_scope: number
    other_protocol: number
    ftp_data_excluded?: number
    ftp_data_guessed?: number
    bad_rows: number
    time_min: string | null
    time_max: string | null
    policy_count: number
    object_count_before: number
    object_count_after: number
    /** 기존 광대역 정책 대비 비율(0~1): 출발지 IP·목적지 IP·출발지×목적지 쌍 */
    coverage?: { src: number | null; dst: number | null; pairs: number | null }
  }
  scope: TargetScope
  candidates: WidePolicyCandidate[]
  verify: {
    missing_count: number
    /** [정책명, 사유] */
    over: [string, string][]
    missing_examples: Record<string, string | number>[]
  }
  out_of_scope_examples: [Record<string, string | number>, string][]
  paste_text: string
  /** 증분 분석일 때만: 기존 분석정책 감안 결과 (candidates는 신규 정책만) */
  incremental?: {
    existing: string[]
    /** 기존 분석정책으로 이미 허용되는 통신 수 */
    covered: number
    modified_flows: number
    new_flows: number
    /** 서비스·목적지가 같은 기존 정책에 출발지만 더하는 수정안 */
    modifications: { policy: string; add_sources: string[]; flow_count: number; src_count: number }[]
    /** 정책명\t추가 출발지\t통신 건수 */
    paste_text: string
  }
  /** NGF 장비 프로젝트에만 있음: 배치파일 요약 */
  ngf?: {
    group_count: number
    zone_missing: boolean
    service_over: string[]
  }
}

export interface ServiceGroup {
  name: string
  code: string
  services: string[]
  applications: string[]
}

export interface ServiceGroupsResponse {
  groups: ServiceGroup[]
  is_default: boolean
}

const base = (id: number) => `/wide-policy/projects/${id}`

export const getWidePolicyProject = async (id: number): Promise<WidePolicyProject> =>
  (await apiClient.get<WidePolicyProject>(base(id))).data

/** alt를 주면 q 또는 alt가 이름에 든 정책을 찾는다 */
export const searchWidePolicyPolicies = async (id: number, q: string, alt = ''): Promise<WidePolicyPolicy[]> =>
  (await apiClient.get<WidePolicyPolicy[]>(`${base(id)}/policies`, { params: alt ? { q, alt } : { q } })).data

export const setWidePolicyTarget = async (id: number, policyId: number): Promise<TargetScope> =>
  (await apiClient.put<TargetScope>(`${base(id)}/target`, { policy_id: policyId })).data

/** 증분 분석용 기존 분석정책 저장(빈 배열이면 일반 분석). 바뀌면 서버가 이전 결과를 지운다 */
export const setWidePolicyExisting = async (id: number, policyIds: number[]): Promise<WidePolicyPolicy[]> =>
  (await apiClient.put<WidePolicyPolicy[]>(`${base(id)}/existing`, { policy_ids: policyIds })).data

export const uploadWidePolicyCsv = async (id: number, file: File): Promise<CsvUploadResult> => {
  const form = new FormData()
  form.append('file', file)
  const res = await apiClient.post<CsvUploadResult>(`${base(id)}/csv`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return res.data
}

export const setWidePolicyOptions = async (
  id: number,
  body: { mapping: ColumnMapping; log_period: string; limits: Limits },
): Promise<WidePolicyConfig> => (await apiClient.put<WidePolicyConfig>(`${base(id)}/options`, body)).data

export const runWidePolicy = async (id: number): Promise<{ analysis_task_id: number }> =>
  (await apiClient.post<{ analysis_task_id: number }>(`${base(id)}/run`)).data

export const getWidePolicyResult = async (id: number): Promise<WidePolicyResult> =>
  (await apiClient.get<WidePolicyResult>(`${base(id)}/result`)).data

export const downloadWidePolicyResult = (id: number): Promise<void> =>
  downloadBlob(`/api/v1${base(id)}/download`, '분석정책.xlsx')

const ngfPolicyUrl = (id: number, inlineGroups: boolean, comment: string) => {
  const q = new URLSearchParams()
  if (inlineGroups) q.set('inline_groups', 'true')
  if (comment.trim()) q.set('comment', comment.trim())
  const qs = q.toString()
  return `/api/v1${base(id)}/download/ngf-policies${qs ? `?${qs}` : ''}`
}

/** comment: 사용자가 입력한 값을 모든 정책 Comment 칸에 넣는다(비우면 빈칸) */
export const downloadNgfPolicyBatch = (id: number, comment = ''): Promise<void> =>
  downloadBlob(ngfPolicyUrl(id, false, comment), 'NGF_정책.xlsx')

/** 그룹 배치파일 없이 정책 배치파일 안에 그룹 멤버까지 적은 버전 */
export const downloadNgfPolicyBatchInlineGroups = (id: number, comment = ''): Promise<void> =>
  downloadBlob(ngfPolicyUrl(id, true, comment), 'NGF_정책_그룹포함.xlsx')

export interface WidePolicyNgfCheck {
  group_count: number
  zone_missing: boolean
  service_over: string[]
  errors: string[]
  warnings: string[]
}

/** 장비 기존 객체를 반영한 NGF 배치파일 사전 점검(재활용·이름 충돌) */
export const getWidePolicyNgfCheck = async (id: number): Promise<WidePolicyNgfCheck> =>
  (await apiClient.get<WidePolicyNgfCheck>(`${base(id)}/ngf-check`)).data

export const downloadNgfGroupBatch = (id: number): Promise<void> =>
  downloadBlob(`/api/v1${base(id)}/download/ngf-groups`, 'NGF_그룹.xlsx')

export const getServiceGroups = async (): Promise<ServiceGroupsResponse> =>
  (await apiClient.get<ServiceGroupsResponse>('/wide-policy/service-groups')).data

export const saveServiceGroups = async (groups: ServiceGroup[]): Promise<ServiceGroupsResponse> =>
  (await apiClient.put<ServiceGroupsResponse>('/wide-policy/service-groups', groups)).data

export const resetServiceGroups = async (): Promise<ServiceGroupsResponse> =>
  (await apiClient.delete<ServiceGroupsResponse>('/wide-policy/service-groups')).data
