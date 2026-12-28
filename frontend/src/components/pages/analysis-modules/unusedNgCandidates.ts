// 미사용 NG 정책 결과에서 삭제 후보를 고르는 순수 로직 (UnusedNgDeletionPanel 전용)

export type Row = Record<string, unknown>

export const ELAPSED_THRESHOLDS = [90, 120, 180, 365] as const
export const NEVER_HIT_UNUSED_DAYS = 99999

export const toNumber = (v: unknown): number | null => {
  if (v == null || v === '' || v === '-') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

/** 기본 조건: NG 정책 + allow + 신청 유형 확인됨(Unknown 제외). */
export const isBaseTarget = (r: Row) =>
  r['NG 정책 여부'] === 'Y'
  && String(r['Action'] ?? '').toLowerCase() === 'allow'
  && r['Request Type'] !== 'Unknown'

/** 미사용 조건: Hit Count 0 이거나 Unused Days가 기준 이상(기본 99999 = 한 번도 안 쓰임). */
export const isUnused = (r: Row, minUnusedDays: number) => {
  if (toNumber(r['Hit Count']) === 0) return true
  const unused = toNumber(r['Unused Days'])
  return unused != null && unused >= minUnusedDays
}

export const usageLabel = (minUnusedDays: number) =>
  minUnusedDays >= NEVER_HIT_UNUSED_DAYS ? 'Hit 0' : `Hit 0 또는 미사용 ${minUnusedDays}일 이상`

/** includeVsys: multi-vsys 장비면 `delete vsys <vsys> rulebase ...`, 아니면 vsys 없이 `delete rulebase ...`. */
export function buildDeleteScript(rows: Row[], device: { name: string; vendor: string }, condition: string, includeVsys: boolean) {
  const header = [
    `# ${device.name} 미사용 NG 정책 삭제 (자동 생성 — 참고용)`,
    `# 조건: ${condition} · ${rows.length}건`,
    '# 분석 시점 스냅샷 기준입니다. 반드시 검토 후 사용하세요.',
  ]
  if (device.vendor.toLowerCase() !== 'paloalto') {
    // NGF 등은 CLI 삭제 명령이 없어 대상 정책 목록만 제공한다 — 장비에서 찾을 수 있게 정책 ID를 함께 적는다.
    const label = (r: Row) => {
      const name = String(r['Rule Name'] ?? '')
      return r['Rule ID'] != null && r['Rule ID'] !== '' ? `${name} (ID ${String(r['Rule ID'])})` : name
    }
    return [...header, '# 이 벤더는 CLI 삭제 명령을 지원하지 않습니다 — 아래 정책을 장비 관리 화면에서 삭제하세요.', '', ...rows.map(label)].join('\n')
  }
  const lines = [...header, '# commit은 주석 처리되어 있습니다 — 확인 후 직접 주석을 해제해 실행하세요.', '', 'configure']
  for (const r of rows) {
    const vsys = includeVsys && r['Vsys'] ? `vsys ${String(r['Vsys'])} ` : ''
    lines.push(`delete ${vsys}rulebase security rules "${String(r['Rule Name'] ?? '')}"`)
  }
  lines.push('', '# commit', 'exit')
  return lines.join('\n')
}
