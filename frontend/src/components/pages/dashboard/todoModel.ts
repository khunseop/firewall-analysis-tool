import type { DwConfig } from '@/api/settings'

/** 이 일수 안에 끝나는 예외를 '곧 만료'로 알린다 */
export const EXCEPTION_SOON_DAYS = 14

const CATEGORIES: { key: string; field: 'id' | 'name' | 'pattern'; label: string }[] = [
  { key: 'request_ids', field: 'id', label: '신청번호' },
  { key: 'static_list', field: 'name', label: '정책명' },
  { key: 'policy_rules', field: 'pattern', label: '패턴' },
]

export interface ExpiringException { category: string; value: string; until: string; daysLeft: number }

const toDay = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

/**
 * 삭제 워크플로우 예외 중 기간이 끝났거나 곧 끝나는 것. 만료된 예외는 실행 때 조용히 무시되므로
 * 정리하거나 연장해야 한다. daysLeft < 0이면 이미 만료.
 */
export function expiringExceptions(config: DwConfig | undefined, now = new Date()): ExpiringException[] {
  const exceptions = (config?.exceptions ?? {}) as Record<string, unknown>
  const today = toDay(now)
  const todayMs = new Date(`${today}T00:00:00`).getTime()
  const out: ExpiringException[] = []
  for (const c of CATEGORIES) {
    const items = Array.isArray(exceptions[c.key]) ? (exceptions[c.key] as unknown[]) : []
    for (const item of items) {
      if (!item || typeof item !== 'object') continue
      const rec = item as Record<string, unknown>
      const until = typeof rec.until === 'string' ? rec.until.slice(0, 10) : ''
      if (!/^\d{4}-\d{2}-\d{2}$/.test(until)) continue
      const daysLeft = Math.round((new Date(`${until}T00:00:00`).getTime() - todayMs) / 86_400_000)
      if (daysLeft > EXCEPTION_SOON_DAYS) continue
      out.push({ category: c.label, value: String(rec[c.field] ?? ''), until, daysLeft })
    }
  }
  return out.sort((a, b) => a.daysLeft - b.daysLeft)
}
