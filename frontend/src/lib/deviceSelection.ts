/**
 * 장비 선택 상태를 사람이 읽는 문구로 바꾼다 — 버튼에 "몇 개"가 아니라 "무엇"을 보여주기 위함.
 * 그룹 장비를 모두 고른 경우(2대 이상 그룹)는 장비 이름 대신 그룹으로 묶어 표기한다.
 */
export interface SelectableDevice {
  id: number
  name: string
  group: string | null
}

export interface SelectionSummary {
  /** 버튼에 쓰는 짧은 문구 */
  label: string
  /** 마우스를 올렸을 때 보여줄 전체 내용 */
  detail: string
  /** 통째로 선택된 그룹 이름 */
  groups: string[]
}

export const NO_SELECTION_LABEL = '장비 선택'

/** 그룹 이름 → 장비 id 목록 (그룹 없는 장비 제외) */
export function groupDevices(devices: SelectableDevice[]): Map<string, number[]> {
  const map = new Map<string, number[]>()
  for (const d of devices) {
    if (!d.group) continue
    const arr = map.get(d.group) ?? []
    arr.push(d.id)
    map.set(d.group, arr)
  }
  return map
}

export function summarizeSelection(devices: SelectableDevice[], ids: number[]): SelectionSummary {
  if (ids.length === 0) return { label: NO_SELECTION_LABEL, detail: '선택된 장비 없음', groups: [] }
  const known = devices.filter((d) => ids.includes(d.id))
  // 장비 목록을 아직 못 받았으면 개수만
  if (known.length === 0) return { label: `장비 ${ids.length}대`, detail: `장비 ${ids.length}대`, groups: [] }
  if (devices.length > 1 && known.length === devices.length) {
    return { label: '전체 장비', detail: `전체 장비 ${devices.length}대`, groups: [] }
  }

  const selected = new Set(known.map((d) => d.id))
  const groups: string[] = []
  const covered = new Set<number>()
  for (const [name, memberIds] of groupDevices(devices)) {
    if (memberIds.length >= 2 && memberIds.every((id) => selected.has(id))) {
      groups.push(name)
      memberIds.forEach((id) => covered.add(id))
    }
  }
  const rest = known.filter((d) => !covered.has(d.id))

  let label: string
  if (groups.length === 0) {
    label = rest.length === 1 ? rest[0].name : `${rest[0].name} 외 ${rest.length - 1}대`
  } else {
    const extra = [
      groups.length > 1 ? `그룹 ${groups.length - 1}개` : '',
      rest.length > 0 ? `장비 ${rest.length}대` : '',
    ].filter(Boolean).join('·')
    label = extra ? `${groups[0]} 그룹 외 ${extra}` : `${groups[0]} 그룹`
  }

  const detail = [
    groups.length > 0 ? `그룹: ${groups.join(', ')}` : '',
    rest.length > 0 ? `장비: ${rest.map((d) => d.name).join(', ')}` : '',
  ].filter(Boolean).join('\n') + `\n(총 ${known.length}대)`

  return { label, detail, groups }
}
