export type CapacityLevel = 'normal' | 'warning' | 'danger'

export function capacityLevel(usage: number | null, threshold: number | null): CapacityLevel {
  if (usage == null || threshold == null || threshold <= 0) return 'normal'
  const ratio = usage / threshold
  if (ratio >= 1) return 'danger'
  if (ratio >= 0.8) return 'warning'
  return 'normal'
}

export const CAPACITY_LEVEL_BAR_COLOR: Record<CapacityLevel, string> = {
  normal: 'bg-status-ok-dot',
  warning: 'bg-status-warn-dot',
  danger: 'bg-status-danger',
}

export const CAPACITY_LEVEL_TEXT_COLOR: Record<CapacityLevel, string> = {
  normal: 'text-status-ok',
  warning: 'text-status-warn',
  danger: 'text-status-danger',
}
