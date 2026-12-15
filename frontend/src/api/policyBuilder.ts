import { apiClient, downloadBlob } from './client'

export interface NewObjectSpec {
  name: string
  object_kind: 'address' | 'service'
  address_type?: 'ip-mask' | 'ip-range' | 'fqdn'
  ip_address?: string
  protocol?: 'tcp' | 'udp'
  port?: string
  description?: string
}

export interface NewPolicyRow {
  row_index: number
  rule_name: string
  rule_action: string
  disabled: boolean
  from_zone: string
  source: string
  source_user: string
  to_zone: string
  destination: string
  service: string
  application: string
  description: string
  log_end: string
  log_setting: string
}

export interface MoveTarget {
  position: 'top' | 'bottom' | 'before' | 'after'
  reference_policy_id: number | null
}

export interface ObjectGapItem {
  name: string
  object_kind: 'address' | 'service'
  referenced_by_rule_names: string[]
}

export interface GeneratedCommand {
  row_index: number
  kind: 'object' | 'policy' | 'move' | 'modify' | 'delete' | 'disable'
  command: string | null
  error: string | null
  counts: Record<string, number> | null
}

export interface InsertionConflict {
  rule_name: string
  conflict_type: 'blocking' | 'shadowing'
  conflicting_policy_id: number
  conflicting_policy_name: string
  reason: string
}

export interface PreviewRow {
  id: number
  rule_name: string
  action: string
  seq: number | null
  is_new: boolean
}

export interface BulkPolicyPlanResponse {
  missing_objects: ObjectGapItem[]
  object_commands: GeneratedCommand[]
  policy_commands: GeneratedCommand[]
  move_commands: GeneratedCommand[]
  modify_commands: GeneratedCommand[]
  delete_commands: GeneratedCommand[]
  disable_commands: GeneratedCommand[]
  conflicts: InsertionConflict[]
  preview_before: PreviewRow[]
  preview_after: PreviewRow[]
  warnings: string[]
  /** 실제로 적용된 vsys 옵션 (명령에 vsys 포함 여부 / 신규 생성 vsys / 장비 정책의 vsys 목록 / 장비 multi-vsys 값) */
  include_vsys: boolean
  vsys: string | null
  available_vsys: string[]
  device_multi_vsys: string | null
  /** 장비 변경 계획 전체의 작성자별 건수(신규 오브젝트 제외) */
  authors?: { username: string; count: number; is_me: boolean }[]
}

/** CLI 생성 옵션. 생략하면 백엔드가 장비 multi-vsys 값으로 기본값을 정한다. */
export interface PlanVsysOptions {
  include_vsys?: boolean
  vsys?: string
  /** 내가 만든 변경만으로 CLI를 만든다 */
  only_mine?: boolean
}

export interface PreviewPolicyRow {
  id: number
  device_id: number
  rule_name: string
  action: string
  seq: number | null
  source: string
  destination: string
  service: string
  application: string | null
  from_zone: string | null
  to_zone: string | null
  user: string | null
  description: string | null
  log_setting: string | null
  enable: boolean | null
  security_profile: string | null
  category: string | null
  last_hit_date: string | null
  hit_count: number | null
  is_active: boolean
  last_seen_at: string | null
  vsys: string | null
  pending_status: 'new' | 'modified' | 'deleted' | 'moved' | null
}

export interface PolicyFieldCompare {
  field: string
  expected: string
  actual: string
  expected_count: number | null
  actual_count: number | null
  match: boolean
}

export interface PolicyVerifyResult {
  rule_name: string
  vsys: string | null
  pending_status: 'new' | 'modified' | 'deleted' | 'moved'
  status: 'match' | 'mismatch'
  fields: PolicyFieldCompare[]
}

export type PendingChangeType = 'create' | 'new_object' | 'modify' | 'delete' | 'move' | 'disable'

export interface PendingPolicyChange {
  id: number
  device_id: number
  change_type: PendingChangeType
  target_policy_id: number | null
  client_key: string
  payload: Record<string, unknown>
  created_by_user_id: number | null
  created_at: string
  /** 목록 조회 응답에만 있다 — 같은 장비에 여러 사람의 변경이 섞여 있을 수 있다 */
  created_by_username?: string | null
  is_mine?: boolean
}

/** 다른 사람이 만든 변경인지 (작성자 정보가 없으면 내 것으로 본다) */
export const isOthersChange = (c: PendingPolicyChange) => c.is_mine === false

/**
 * 대기중 변경 목록에서 create 항목만 붙여넣은 순서(배치 timestamp → row_index)로 재정렬한다.
 * 다른 유형 항목의 자리는 그대로 두고 create가 차지한 자리만 정렬 결과로 채운다 —
 * 백엔드 `sort_create_changes`와 같은 기준이라 패널·그리드·CLI의 순서가 일치한다.
 */
export const sortCreatesInPasteOrder = (changes: PendingPolicyChange[]): PendingPolicyChange[] => {
  const stamp = (c: PendingPolicyChange) => {
    const n = Number((c.client_key ?? '').split('-').pop())
    return Number.isFinite(n) ? n : c.id
  }
  const rowIndex = (c: PendingPolicyChange) => Number((c.payload as { row_index?: number }).row_index ?? 0)
  const sorted = changes
    .filter((c) => c.change_type === 'create')
    .sort((a, b) => stamp(a) - stamp(b) || rowIndex(a) - rowIndex(b))
  let next = 0
  return changes.map((c) => (c.change_type === 'create' ? sorted[next++] : c))
}

export const listPendingChanges = async (deviceId: number): Promise<PendingPolicyChange[]> => {
  const res = await apiClient.get<PendingPolicyChange[]>(`/policy-builder/${deviceId}/pending-changes`)
  return res.data
}

export const addPendingChange = async (
  deviceId: number,
  payload: { change_type: PendingChangeType; target_policy_id?: number | null; client_key: string; payload: Record<string, unknown> },
): Promise<PendingPolicyChange> => {
  const res = await apiClient.post<PendingPolicyChange>(`/policy-builder/${deviceId}/pending-changes`, payload)
  return res.data
}

/** 여러 건을 요청 순서대로 한 번에 저장한다(순서 = 배치 순서). */
export const addPendingChangesBulk = async (
  deviceId: number,
  payloads: { change_type: PendingChangeType; target_policy_id?: number | null; client_key: string; payload: Record<string, unknown> }[],
): Promise<PendingPolicyChange[]> => {
  const res = await apiClient.post<PendingPolicyChange[]>(`/policy-builder/${deviceId}/pending-changes/bulk`, payloads)
  return res.data
}

export const updatePendingChange = async (
  deviceId: number,
  changeId: number,
  payload: Record<string, unknown>,
): Promise<PendingPolicyChange> => {
  const res = await apiClient.patch<PendingPolicyChange>(`/policy-builder/${deviceId}/pending-changes/${changeId}`, { payload })
  return res.data
}

export const removePendingChange = async (deviceId: number, changeId: number): Promise<void> => {
  await apiClient.delete(`/policy-builder/${deviceId}/pending-changes/${changeId}`)
}

export const getPreviewOrder = async (deviceId: number): Promise<PreviewPolicyRow[]> => {
  const res = await apiClient.get<PreviewPolicyRow[]>(`/policy-builder/${deviceId}/preview-order`)
  return res.data
}

/** 기존 정책 1건에 쌓인 수정/삭제/이동/비활성화 대기중 변경사항을 모두 취소한다. */
export const revertPolicyPendingChanges = async (deviceId: number, policyId: number): Promise<void> => {
  await apiClient.delete(`/policy-builder/${deviceId}/pending-changes/policy/${policyId}`)
}

/** onlyMine이면 내가 만든 변경만 지운다 — 다른 사람의 변경은 그대로 둔다 */
export const clearPendingChanges = async (deviceId: number, onlyMine = false): Promise<void> => {
  await apiClient.delete(`/policy-builder/${deviceId}/pending-changes`, { params: onlyMine ? { only_mine: true } : undefined })
}

/**
 * 신규 정책 생성(create) 변경사항이 취소되면, 그 정책만 참조하던 신규 오브젝트(new_object)
 * 변경사항이 고아로 남을 수 있다 — 남은 create 변경사항 중 어느 것도 이름을 참조하지 않는
 * new_object만 골라 정리한다. `remainingChanges`는 삭제 대상을 제외한, 정리 시점의 전체 목록.
 */
export const cleanupOrphanNewObjects = async (deviceId: number, remainingChanges: PendingPolicyChange[]): Promise<void> => {
  const referencedNames = new Set<string>()
  const addName = (raw: string) => {
    for (const token of raw.split(',')) {
      const name = token.trim().replace(/^"|"$/g, '')
      if (name) referencedNames.add(name)
    }
  }
  for (const c of remainingChanges) {
    for (const field of ['source', 'destination', 'service']) {
      if (c.change_type === 'create') addName(String(c.payload[field] ?? ''))
      // 정책 수정(modify)이 추가하는 토큰도 신규 오브젝트를 참조할 수 있다.
      else if (c.change_type === 'modify') addName(((c.payload[field] as { added?: string[] } | undefined)?.added ?? []).join(','))
    }
  }
  const orphaned = remainingChanges.filter(
    (c) => c.change_type === 'new_object' && !referencedNames.has(String(c.payload.name ?? ''))
  )
  await Promise.all(orphaned.map((c) => removePendingChange(deviceId, c.id)))
}

export const checkObjectGaps = async (deviceId: number, newPolicies: NewPolicyRow[]): Promise<ObjectGapItem[]> => {
  const res = await apiClient.post(`/policy-builder/${deviceId}/object-gaps`, { new_policies: newPolicies })
  return res.data.missing_objects
}

export const verifyAgainstDevice = async (deviceId: number): Promise<PolicyVerifyResult[]> => {
  const res = await apiClient.get<PolicyVerifyResult[]>(`/policy-builder/${deviceId}/verify`)
  return res.data
}

export interface PendingSummaryRow { device_id: number; device_name: string; mine: number; others: number }

/** 변경 계획이 남아 있는 장비마다 내 변경·다른 사람 변경 건수 */
export const getPendingSummary = async (): Promise<PendingSummaryRow[]> => {
  const res = await apiClient.get<PendingSummaryRow[]>('/policy-builder/pending-summary')
  return res.data
}

export const planBulkPolicy = async (
  deviceId: number,
  payload: PlanVsysOptions = {},
): Promise<BulkPolicyPlanResponse> => {
  const res = await apiClient.post<BulkPolicyPlanResponse>(`/policy-builder/${deviceId}/plan`, payload)
  return res.data
}

export function newPolicyRowDefaults(rowIndex: number): NewPolicyRow {
  return {
    row_index: rowIndex,
    rule_name: '',
    rule_action: 'allow',
    disabled: false,
    from_zone: '',
    source: '',
    source_user: '',
    to_zone: '',
    destination: '',
    service: '',
    application: '',
    description: '',
    log_end: '',
    log_setting: '',
  }
}

// ─── 정책 비교 ────────────────────────────────────────────────────────────────

export interface PolicyCompareRef {
  id: number
  rule_name: string
  seq: number | null
  pending_status: string | null
}

export interface SourcedValue {
  value: string
  /** 이 값을 가진 B 정책 id들 */
  sources: number[]
}

export interface PolicyNameDiff {
  only_a: string[]
  common: SourcedValue[]
  only_b: SourcedValue[]
}

export interface PolicyRangeDiff extends PolicyNameDiff {
  /** 범위로 풀 수 없는 항목(FQDN·IPv6·application-default 등) — 범위 비교에서 빠진다 */
  unresolved_a: string[]
  unresolved_b: SourcedValue[]
}

export interface PolicyFieldDiff {
  field: string
  label: string
  same: boolean
  names: PolicyNameDiff
  ranges: PolicyRangeDiff | null
}

export interface PolicyCompareResult {
  a: PolicyCompareRef
  b: PolicyCompareRef[]
  fields: PolicyFieldDiff[]
}

/** 정책 A와 B(1개 이상)를 필드별로 비교한다. 음수 id는 편집모드의 대기 신규 정책.
 *  applyPending: 편집모드면 true(대기 변경 반영), 일반 모드면 false(화면과 같은 동기화 기준 값) */
export const comparePolicies = async (
  deviceId: number, aId: number, bIds: number[], applyPending: boolean,
): Promise<PolicyCompareResult> => {
  const { data } = await apiClient.post<PolicyCompareResult>(`/policy-builder/${deviceId}/compare`, {
    a_id: aId, b_ids: bIds, apply_pending: applyPending,
  })
  return data
}

// ── SECUI NGF: 새 정책 배치파일 + 수동 작업 목록 ─────────────────────────────

export interface NgfBatchCheck {
  create_count: number
  /** 장비에서 손으로 할 작업 수(새 정책 위치 포함) */
  manual_count: number
  group_count: number
  service_over: string[]
  errors: string[]
  warnings: string[]
}

const ngfQuery = (params: Record<string, string | boolean>) => {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, String(v))
  const s = q.toString()
  return s ? `?${s}` : ''
}

export const ngfBatchCheck = async (deviceId: number, onlyMine = false): Promise<NgfBatchCheck> => {
  const res = await apiClient.get<NgfBatchCheck>(`/policy-builder/${deviceId}/ngf-batch/check${ngfQuery({ only_mine: onlyMine })}`)
  return res.data
}

export const downloadNgfBatchPolicies = (deviceId: number, comment: string, onlyMine = false): Promise<void> =>
  downloadBlob(`/api/v1/policy-builder/${deviceId}/ngf-batch/policies${ngfQuery({ comment: comment.trim(), only_mine: onlyMine })}`, 'NGF_정책.xlsx')

export const downloadNgfBatchWorklist = (deviceId: number, onlyMine = false): Promise<void> =>
  downloadBlob(`/api/v1/policy-builder/${deviceId}/ngf-batch/worklist${ngfQuery({ only_mine: onlyMine })}`, 'NGF_작업목록.xlsx')
