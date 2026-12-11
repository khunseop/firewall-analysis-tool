import { generateId, type FilterTree } from '@/components/shared/queryBuilderModel'

/** 빠른 검색어 한 칸을 무엇으로 읽었는지 — 입력창 옆에 보여 주고 조건으로 바꾼다 */
export type QuickSearchKind = 'ip' | 'port' | 'name'

const IPV4 = String.raw`(?:\d{1,3}\.){3}\d{1,3}`
const IP_TOKEN = new RegExp(`^${IPV4}(?:/\\d{1,2}|-${IPV4})?$`)
const PORT_TOKEN = /^(?:(?:tcp|udp)\/)?\d{1,5}(?:-\d{1,5})?$/i

const tokensOf = (text: string) => text.split(',').map((t) => t.trim()).filter(Boolean)

export function detectQuickSearchKind(text: string): QuickSearchKind | null {
  const tokens = tokensOf(text)
  if (tokens.length === 0) return null
  if (tokens.every((t) => IP_TOKEN.test(t))) return 'ip'
  if (tokens.every((t) => PORT_TOKEN.test(t))) return 'port'
  return 'name'
}

/** 입력창 옆 안내 문구 (조사까지 포함) */
export const QUICK_SEARCH_KIND_LABEL: Record<QuickSearchKind, string> = {
  ip: '출발지·목적지 IP로 검색',
  port: '서비스 포트로 검색',
  name: '정책명으로 검색',
}

/** 빠른 검색어를 상세 검색 조건으로 바꾼다. IP는 출발지 또는 목적지와 겹치는 정책을 찾는다. */
export function quickSearchTree(text: string): FilterTree {
  const kind = detectQuickSearchKind(text)
  if (!kind) return []
  const value = tokensOf(text).join(', ')
  const conditions = kind === 'ip'
    ? [
        { field: 'src_ip', operator: 'overlaps' as const, value, joinOperator: 'OR' as const },
        { field: 'dst_ip', operator: 'overlaps' as const, value, joinOperator: 'OR' as const },
      ]
    : kind === 'port'
      ? [{ field: 'service', operator: 'overlaps' as const, value, joinOperator: 'AND' as const }]
      : [{ field: 'rule_name', operator: 'contains' as const, value, joinOperator: 'AND' as const }]
  return [{ id: generateId(), joinOperator: 'AND', conditions: conditions.map((c) => ({ ...c, negate: false })) }]
}
