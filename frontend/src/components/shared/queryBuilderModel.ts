/**
 * QueryBuilder의 필드 정의·타입·요청 변환 유틸 (비컴포넌트 — react-refresh 분리)
 */
import type { FilterExprNode, FilterLeafNode } from '@/api/firewall'

export function generateId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID()
  return Math.random().toString(36).slice(2) + Date.now().toString(36)
}

// ─── 필드 정의 ────────────────────────────────────────────────────────────────

type FieldType = 'text' | 'date' | 'select'
/**
 * 연산자는 모든 필드에서 같은 뜻이다. '아님'은 연산자가 아니라 조건의 제외(negate) 토글로 표현한다.
 * - 텍스트: equals(전체 일치) / contains(글자 포함). 목록 필드(객체명·애플리케이션·사용자)는 항목 단위
 * - IP·서비스: overlaps(겹침, 기본) / equals(범위 정확히 같음) / covers(입력값을 감싸는 항목 있음) /
 *   within(입력값 범위 안 항목 있음) / only_within(모든 항목이 입력값 범위 안)
 * - 마지막 매칭: gte(이후) / lte(이전) / is_empty(기록 없음)
 */
export type OperatorKey = 'equals' | 'contains' | 'overlaps' | 'covers' | 'within' | 'only_within' | 'gte' | 'lte' | 'is_empty'

interface FieldOption { value: string; label: string }

interface FieldDef {
  key: string
  label: string
  type: FieldType
  operators: OperatorKey[]
  /** 제외(negate) 토글을 보여줄지 */
  negatable: boolean
  options?: FieldOption[]
  placeholder?: string
}

const TEXT_OPS: OperatorKey[] = ['contains', 'equals']
const RANGE_OPS: OperatorKey[] = ['overlaps', 'equals', 'covers', 'within', 'only_within']

export const QB_FIELDS: FieldDef[] = [
  { key: 'rule_name',     label: '정책명',          type: 'text',   operators: TEXT_OPS, negatable: true, placeholder: 'web-policy, http-rule' },
  { key: 'vsys',          label: '가상시스템',       type: 'text',   operators: TEXT_OPS, negatable: true, placeholder: 'vsys1' },
  { key: 'src_ip',        label: '출발지 IP',        type: 'text',   operators: RANGE_OPS, negatable: true, placeholder: '10.0.0.0/8, 192.168.0.0/16' },
  { key: 'dst_ip',        label: '목적지 IP',        type: 'text',   operators: RANGE_OPS, negatable: true, placeholder: '0.0.0.0/0, 10.0.0.0/8' },
  { key: 'src_name',      label: '출발지 객체명',    type: 'text',   operators: TEXT_OPS, negatable: true, placeholder: 'host-A, host-B' },
  { key: 'dst_name',      label: '목적지 객체명',    type: 'text',   operators: TEXT_OPS, negatable: true, placeholder: 'server-group, web-server' },
  { key: 'service',       label: '서비스/포트',      type: 'text',   operators: RANGE_OPS, negatable: true, placeholder: 'tcp/443, 8000-8080' },
  { key: 'service_name',  label: '서비스 객체명',    type: 'text',   operators: TEXT_OPS, negatable: true, placeholder: 'svc-https, svc-http' },
  { key: 'action',        label: '액션',             type: 'select', operators: ['equals'], negatable: true,
    options: ['allow', 'deny', 'drop', 'reset-client', 'reset-server', 'reset-both'].map(v => ({ value: v, label: v })) },
  { key: 'enable',        label: '활성화',           type: 'select', operators: ['equals'], negatable: false,
    options: [{ value: 'true', label: '활성' }, { value: 'false', label: '비활성' }] },
  { key: 'user',          label: '사용자',           type: 'text',   operators: TEXT_OPS, negatable: true, placeholder: '' },
  { key: 'application',   label: '애플리케이션',     type: 'text',   operators: TEXT_OPS, negatable: true, placeholder: '' },
  { key: 'description',   label: '설명',             type: 'text',   operators: TEXT_OPS, negatable: true, placeholder: '' },
  { key: 'last_hit',      label: '마지막 매칭',      type: 'date',   operators: ['gte', 'lte', 'is_empty'], negatable: false },
]

/** IP·서비스 필드 → 'any' 여부를 볼 객체명 필드 (any 객체 제외에 쓴다) */
export const ANY_NAME_FIELD: Record<string, string> = {
  src_ip: 'src_name',
  dst_ip: 'dst_name',
  service: 'service_name',
}

export const OP_LABELS: Record<OperatorKey, string> = {
  equals:      '=',
  contains:    '포함',
  overlaps:    '겹침',
  covers:      '검색값 포함',
  within:      '검색값 안',
  only_within: '검색값 안에만',
  gte:         '이후 (≥)',
  lte:         '이전 (≤)',
  is_empty:    '기록 없음',
}

// 연산자 드롭다운 title 툴팁용 설명
export const OP_DESCRIPTIONS: Partial<Record<OperatorKey, string>> = {
  equals:      '입력값과 똑같은 항목이 있는 정책 (다른 항목이 함께 있어도 나옴)',
  contains:    '입력값 글자가 들어 있는 정책',
  overlaps:    '입력값과 범위가 조금이라도 겹치는 항목이 있는 정책 — 넓은 대역·any 포함',
  covers:      '입력값을 통째로 감싸는 항목이 있는 정책 — 예: 1.1.1.1 → 1.1.1.1-1.1.1.3·1.1.1.0/24·any 정책',
  within:      '입력값 범위 안에 들어가는 항목이 하나라도 있는 정책 — any·넓은 대역만 있는 정책은 제외',
  only_within: '모든 항목이 입력값 범위 안에 들어가는 정책 — 범위 밖 항목이 있으면 제외',
  is_empty:    '사용된 기록이 아예 없는 정책',
}

/** 값 입력이 필요 없는 연산자 */
export function operatorNeedsValue(op: OperatorKey): boolean {
  return op !== 'is_empty'
}

// ─── IP/CIDR 값 검증 (src_ip, dst_ip 필드용) ───────────────────────────────────

const IPV4_OCTET = '(25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d|0)'
const IPV4_RE = new RegExp(`^${IPV4_OCTET}(\\.${IPV4_OCTET}){3}$`)

function isValidIpv4(s: string): boolean {
  return IPV4_RE.test(s.trim())
}

function isValidIpToken(token: string): boolean {
  const t = token.trim()
  if (!t) return true
  if (t.toLowerCase() === 'any') return true
  if (t.includes('/')) {
    const [addr, prefix] = t.split('/')
    if (!isValidIpv4(addr)) return false
    const p = Number(prefix)
    return Number.isInteger(p) && p >= 0 && p <= 32
  }
  if (t.includes('-')) {
    const [a, b] = t.split('-')
    return isValidIpv4(a) && isValidIpv4(b)
  }
  return isValidIpv4(t)
}

/** 콤마 구분 IP/CIDR 값 중 형식이 잘못된 토큰만 반환 (src_ip/dst_ip 필드 검증용) */
export function findInvalidIpTokens(value: string): string[] {
  return value.split(',').map(s => s.trim()).filter(Boolean).filter(t => !isValidIpToken(t))
}

const PORT_RE = /^\d{1,5}(-\d{1,5})?$/

function isValidServiceToken(token: string): boolean {
  const t = token.trim().toLowerCase()
  if (!t || t === 'any') return true
  const ports = t.includes('/') ? t.split('/', 2)[1] : t
  if (ports === 'any') return true
  if (!PORT_RE.test(ports)) return false
  const [a, b = a] = ports.split('-').map(Number)
  return a <= b && b <= 65535
}

/** 콤마 구분 서비스 값 중 포트로 해석되지 않는 토큰 (서비스/포트 필드 검증용 — 이름은 '서비스 객체명'으로) */
export function findInvalidServiceTokens(value: string): string[] {
  return value.split(',').map(s => s.trim()).filter(Boolean).filter(t => !isValidServiceToken(t))
}

// ─── 타입 ─────────────────────────────────────────────────────────────────────

export interface Condition {
  field: string
  operator: OperatorKey
  value: string
  /** 제외: 조건에 맞는 정책을 뺀다 */
  negate?: boolean
}

/**
 * joinOperator: 한 그룹 안의 조건은 모두 같은 연결(AND만 또는 OR만)을 쓴다 — 섞으려면 그룹을 나눈다.
 * 그룹 사이 연결도 하나로 통일한다. (위에서부터 차례로 묶이는 혼동 방지)
 */
export interface ConditionWithJoin extends Condition {
  joinOperator: 'AND' | 'OR'
}

export interface ConditionGroup {
  id: string
  conditions: ConditionWithJoin[]
  joinOperator: 'AND' | 'OR'
}

export type FilterTree = ConditionGroup[]

export function getFieldDef(key: string): FieldDef {
  return QB_FIELDS.find(f => f.key === key) ?? QB_FIELDS[0]
}

export function newCondition(fieldKey: string, join: 'AND' | 'OR' = 'AND'): ConditionWithJoin {
  const def = getFieldDef(fieldKey)
  return {
    field: def.key, operator: def.operators[0], negate: false, joinOperator: join,
    value: def.type === 'select' ? def.options![0].value : '',
  }
}

/** 그룹 안 조건 연결 (첫 조건 기준 — 모두 같게 유지된다) */
export function groupInnerJoin(group: ConditionGroup): 'AND' | 'OR' {
  return group.conditions[0]?.joinOperator ?? 'AND'
}

/** 그룹 사이 연결 (첫 그룹 기준 — 모두 같게 유지된다) */
export function treeOuterJoin(tree: FilterTree): 'AND' | 'OR' {
  return tree[0]?.joinOperator ?? 'AND'
}

/** 값이 채워진(검색에 쓰일) 조건인지 — '기록 없음'처럼 값이 필요 없는 연산자는 항상 채워진 것으로 본다 */
export function isConditionFilled(c: Condition): boolean {
  return !operatorNeedsValue(c.operator) || c.value.trim() !== ''
}

// ─── 헬퍼 ─────────────────────────────────────────────────────────────────────

export function conditionsToFilterTree(conditions: Condition[], join: 'AND' | 'OR' = 'AND'): FilterTree {
  if (conditions.length === 0) return []
  return [{
    id: generateId(),
    joinOperator: 'AND',
    conditions: conditions.map(c => ({ negate: false, ...c, joinOperator: join })),
  }]
}

function buildLeafNode(c: Condition): FilterLeafNode {
  return { type: 'LEAF', field: c.field, operator: c.operator, value: c.value, negate: !!c.negate }
}

function buildGroupExpr(group: ConditionGroup): FilterExprNode | null {
  const valid = group.conditions.filter(isConditionFilled)
  if (valid.length === 0) return null
  if (valid.length === 1) return buildLeafNode(valid[0])
  return { type: groupInnerJoin(group), children: valid.map(buildLeafNode) }
}

// ─── 요청 변환 ────────────────────────────────────────────────────────────────

/** 검색 요청은 항상 조건식(filter_expression) 하나로 보낸다 — 화면과 서버의 판정 기준이 한 곳에만 있도록. */
export function buildRequestFromFilterTree(
  tree: FilterTree,
  deviceIds: number[],
): Record<string, unknown> {
  const groups = tree.map(buildGroupExpr).filter((g): g is FilterExprNode => g !== null)
  if (groups.length === 0) return { device_ids: deviceIds }
  const expr: FilterExprNode = groups.length === 1 ? groups[0] : { type: treeOuterJoin(tree), children: groups }
  return { device_ids: deviceIds, filter_expression: expr }
}

// ─── 이전 형식 변환 (저장된 검색 조건·프리셋) ────────────────────────────────

type LegacyCondition = Omit<ConditionWithJoin, 'operator'> & { operator: string }

const RANGE_FIELDS = new Set(['src_ip', 'dst_ip', 'service'])

/**
 * 연산자 통일 이전에 저장된 조건을 같은 결과가 나오도록 새 형식으로 바꾼다.
 * - ≠/미포함 → =/포함 + 제외
 * - IP '포함'은 겹침이었고, 서비스 '='도 겹침이었다
 * - 마지막 매칭 시작/종료 → 마지막 매칭 이후/이전
 * - 섞여 있던 AND/OR은 첫 연결로 통일한다 (섞인 식은 표현할 수 없음)
 */
export function migrateLegacyTree(tree: unknown): FilterTree {
  if (!Array.isArray(tree)) return []
  const groups = (tree as { id?: string; joinOperator?: 'AND' | 'OR'; conditions?: LegacyCondition[] }[])
    .filter(g => Array.isArray(g.conditions) && g.conditions.length > 0)
  const outer = groups[0]?.joinOperator ?? 'AND'
  return groups.map(g => {
    const inner = g.conditions![0].joinOperator ?? 'AND'
    return {
      id: g.id ?? generateId(),
      joinOperator: outer,
      conditions: g.conditions!.map(c => {
        let { field, operator } = c
        let negate = !!c.negate
        if (operator === 'not_equals') { operator = 'equals'; negate = true }
        if (operator === 'not_contains') { operator = 'contains'; negate = true }
        if (RANGE_FIELDS.has(field) && operator === 'contains') operator = 'overlaps'
        if (field === 'service' && operator === 'equals') operator = 'overlaps'
        if (field === 'last_hit_from') { field = 'last_hit'; operator = 'gte' }
        if (field === 'last_hit_to') { field = 'last_hit'; operator = 'lte' }
        return { field, operator: operator as OperatorKey, value: c.value ?? '', negate, joinOperator: inner }
      }),
    }
  })
}
