import type { ICellRendererComp, ICellRendererParams } from '@ag-grid-community/core'
import { daysSinceHit } from '@/lib/utils'

/** 액션 칸 글자색 — 배지 없이 차단·거부만 색으로 드러낸다(허용은 기본 글자색). */
export const ACTION_TEXT: Record<string, string> = {
  deny:   'text-status-danger font-bold',
  drop:   'text-status-danger font-bold',
  reject: 'text-orange-700 font-semibold',
}

const splitNames = (value: string | null | undefined) =>
  (value ?? '').split(',').map((s) => s.trim()).filter(Boolean)

/**
 * 출발지·목적지·서비스·사용자 칸 렌더러 — 이름 목록은 칸 폭에 맞춰 말줄임하고, 생략 개수(+N)는 항상 오른쪽에 보이게 한다.
 * React 컴포넌트가 아닌 순수 DOM 렌더러라 스크롤 때 셀마다 React 트리를 만들지 않는다.
 * cellRendererParams: { max: 보일 이름 수(기본 2), csv: true면 따옴표 CSV 파싱(LDAP DN 등) }
 */
export class NameListRenderer implements ICellRendererComp {
  private eGui!: HTMLSpanElement

  init(params: ICellRendererParams & { max?: number; csv?: boolean }) {
    this.eGui = document.createElement('span')
    this.eGui.className = 'flex items-center gap-1 min-w-0 w-full'
    this.render(params)
  }

  getGui() { return this.eGui }

  refresh(params: ICellRendererParams & { max?: number; csv?: boolean }) {
    this.render(params)
    return true
  }

  private render({ value, max = 2, csv = false }: ICellRendererParams & { max?: number; csv?: boolean }) {
    const names = csv ? (value ? parseCSVTokens(String(value)) : []) : splitNames(value)
    this.eGui.replaceChildren()
    this.eGui.title = names.length > max ? names.join(', ') : ''
    const list = document.createElement('span')
    list.className = 'truncate'
    list.textContent = names.length ? names.slice(0, max).join(', ') : '-'
    this.eGui.append(list)
    if (names.length > max) {
      const extra = document.createElement('span')
      extra.className = 'shrink-0 font-semibold text-ds-on-surface-variant'
      extra.textContent = `+${names.length - max}`
      this.eGui.append(extra)
    }
  }
}

/** 마지막 사용일 — 글자와 글자색 */
export function lastHitText(value: string | null | undefined): string {
  if (!value) return '사용 기록 없음'
  const days = daysSinceHit(value)
  if (days === null) return '-'
  return days >= 90 ? `${days}일 미사용` : `${days}일 전`
}

export function lastHitClass(value: string | null | undefined): string {
  if (!value) return 'text-status-warn font-medium'
  const days = daysSinceHit(value)
  if (days === null) return 'text-ds-on-surface-muted'
  if (days >= 90) return 'text-ds-error font-semibold'
  if (days >= 30) return 'text-status-warn font-medium'
  return 'text-ds-on-surface-variant'
}

export type PendingStatus = 'new' | 'modified' | 'deleted' | 'moved'

/** 편집모드 행 상태 — 색(행 틴트)에만 의존하지 않도록 라벨 배지와 패널 범례에서 같이 쓴다. */
export const PENDING_STATUS_META: Record<PendingStatus, { label: string; badge: string; dot: string; tint: string }> = {
  new:      { label: '신규', badge: 'bg-emerald-100 text-status-ok', dot: 'bg-emerald-500', tint: 'rgba(16,185,129,0.10)' },
  modified: { label: '수정', badge: 'bg-amber-100 text-status-warn',     dot: 'bg-amber-500', tint: 'rgba(245,158,11,0.10)' },
  deleted:  { label: '삭제', badge: 'bg-red-100 text-status-danger',         dot: 'bg-red-500', tint: 'rgba(239,68,68,0.10)' },
  moved:    { label: '이동', badge: 'bg-blue-100 text-blue-800',       dot: 'bg-blue-500', tint: 'rgba(59,130,246,0.10)' },
}

/**
 * 콤마 구분 문자열을 파싱합니다. LDAP DN처럼 값 내부에 콤마가 있는 경우
 * list_to_string이 생성한 quoted CSV 형식("v1,v2","v3,v4")을 올바르게 처리합니다.
 */
export function parseCSVTokens(value: string): string[] {
  const tokens: string[] = []
  let current = ''
  let inQuotes = false
  for (const ch of value) {
    if (ch === '"') {
      inQuotes = !inQuotes
    } else if (ch === ',' && !inQuotes) {
      const trimmed = current.trim()
      if (trimmed) tokens.push(trimmed)
      current = ''
    } else {
      current += ch
    }
  }
  const trimmed = current.trim()
  if (trimmed) tokens.push(trimmed)
  return tokens
}

/** parseCSVTokens로 파싱한 뒤, 콤마를 포함한 토큰을 따옴표로 재감싸 list_to_string 형식으로 복원합니다. */
export function formatCSVField(value: string | null | undefined): string {
  if (!value) return ''
  const tokens = parseCSVTokens(value)
  return tokens.map(t => t.includes(',') ? `"${t}"` : t).join(',')
}
