import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { Copy, FileCode2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { saveBlob } from '@/api/client'
import type { ResultPanelProps } from './types'

type Row = Record<string, unknown>

const ELAPSED_THRESHOLDS = [90, 120, 180, 365] as const
const NEVER_HIT_UNUSED_DAYS = 99999

const toNumber = (v: unknown): number | null => {
  if (v == null || v === '' || v === '-') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

/** 기본 조건: NG 정책 + allow + 신청 유형 확인됨(Unknown 제외). */
const isBaseTarget = (r: Row) =>
  r['NG 정책 여부'] === 'Y'
  && String(r['Action'] ?? '').toLowerCase() === 'allow'
  && r['Request Type'] !== 'Unknown'

/** 미사용 조건: Hit Count 0 이거나 Unused Days가 기준 이상(기본 99999 = 한 번도 안 쓰임). */
const isUnused = (r: Row, minUnusedDays: number) => {
  if (toNumber(r['Hit Count']) === 0) return true
  const unused = toNumber(r['Unused Days'])
  return unused != null && unused >= minUnusedDays
}

const usageLabel = (minUnusedDays: number) =>
  minUnusedDays >= NEVER_HIT_UNUSED_DAYS ? 'Hit 0' : `Hit 0 또는 미사용 ${minUnusedDays}일 이상`

function buildDeleteScript(rows: Row[], device: { name: string; vendor: string }, condition: string) {
  const header = [
    `# ${device.name} 미사용 NG 정책 삭제 (자동 생성 — 참고용)`,
    `# 조건: ${condition} · ${rows.length}건`,
    '# 분석 시점 스냅샷 기준입니다. 반드시 검토 후 사용하세요.',
  ]
  if (device.vendor.toLowerCase() !== 'paloalto') {
    // NGF 등은 CLI 삭제 명령이 없어 대상 정책 ID 목록만 제공한다.
    return [...header, '# 이 벤더는 CLI 삭제 명령을 지원하지 않습니다 — 아래 정책을 장비 관리 화면에서 삭제하세요.', '', ...rows.map((r) => String(r['Rule Name'] ?? ''))].join('\n')
  }
  const lines = [...header, '# commit은 주석 처리되어 있습니다 — 확인 후 직접 주석을 해제해 실행하세요.', '', 'configure']
  for (const r of rows) {
    const vsys = r['Vsys'] ? `vsys ${String(r['Vsys'])} ` : ''
    lines.push(`delete ${vsys}rulebase security rules "${String(r['Rule Name'] ?? '')}"`)
  }
  lines.push('', '# commit', 'exit')
  return lines.join('\n')
}

/** 미사용 NG 정책 결과에서 삭제 후보를 조건별로 미리 세어 보고, 고른 조건으로 표·Excel·삭제 명령을 만든다. */
export function UnusedNgDeletionPanel({ results, device, onFilteredChange }: ResultPanelProps) {
  const [minElapsed, setMinElapsed] = useState<number>(90)
  const [minUnusedDays, setMinUnusedDays] = useState<number>(NEVER_HIT_UNUSED_DAYS)
  const [applied, setApplied] = useState(false)

  const unusedBase = useMemo(
    () => results.filter((r) => isBaseTarget(r) && isUnused(r, minUnusedDays)),
    [results, minUnusedDays],
  )
  const countsByElapsed = useMemo(
    () => ELAPSED_THRESHOLDS.map((t) => unusedBase.filter((r) => (toNumber(r['경과일']) ?? -1) >= t).length),
    [unusedBase],
  )
  const candidates = useMemo(
    () => unusedBase.filter((r) => (toNumber(r['경과일']) ?? -1) >= minElapsed),
    [unusedBase, minElapsed],
  )

  useEffect(() => { onFilteredChange(applied ? candidates : null) }, [applied, candidates, onFilteredChange])

  const condition = `NG정책 + ${usageLabel(minUnusedDays)} + 생성일 ${minElapsed}일 이상`
  const shareText = `${condition}: ${candidates.length}건`

  const copyShare = async () => {
    try {
      await navigator.clipboard.writeText(shareText)
      toast.success('요약을 복사했습니다.')
    } catch {
      toast.error('클립보드에 복사하지 못했습니다.')
    }
  }

  const downloadScript = () => {
    if (!device) return
    const content = buildDeleteScript(candidates, device, condition)
    saveBlob(new Blob([content], { type: 'text/plain' }), `삭제명령_미사용NG_${device.name}_${minElapsed}일.txt`)
  }

  return (
    <div className="card rounded-xl px-5 py-4 flex flex-col gap-3">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-13 font-semibold text-ds-on-surface">삭제 후보</p>
          <p className="text-11 text-ds-on-surface-variant mt-0.5">
            기본 조건: NG 정책 여부 Y · 액션 allow · 신청 유형 Unknown 제외
          </p>
        </div>
        <label className="flex items-center gap-2 text-12 text-ds-on-surface cursor-pointer shrink-0">
          <input type="checkbox" checked={applied} onChange={(e) => setApplied(e.target.checked)} />
          결과 표·Excel에 후보만 표시
        </label>
      </div>

      <div className="flex flex-wrap items-end gap-6">
        <div className="space-y-1.5">
          <span className="text-10 font-bold uppercase tracking-widest text-ds-slate">생성일(경과일) 기준</span>
          <div className="flex gap-1.5">
            {ELAPSED_THRESHOLDS.map((t, i) => (
              <button
                key={t}
                type="button"
                onClick={() => setMinElapsed(t)}
                aria-pressed={minElapsed === t}
                className={`px-3 py-1.5 rounded-md text-12 border tabular-nums ${minElapsed === t
                  ? 'border-ds-tertiary bg-ds-tertiary/10 text-ds-on-surface font-semibold'
                  : 'border-ds-outline-variant/30 text-ds-on-surface-variant hover:text-ds-on-surface'}`}
              >
                {t}일 이상 · {countsByElapsed[i]}건
              </button>
            ))}
          </div>
        </div>
        <div className="space-y-1.5">
          <label htmlFor="ng-min-unused" className="text-10 font-bold uppercase tracking-widest text-ds-slate">
            미사용 기준 (Hit 0 또는 Unused Days 이상)
          </label>
          <input
            id="ng-min-unused"
            type="number"
            min={0}
            value={minUnusedDays}
            onChange={(e) => setMinUnusedDays(Math.max(0, Number(e.target.value) || 0))}
            className="w-28 h-9 px-3 text-sm bg-ds-surface-container-low border border-ds-outline-variant/30 rounded-md focus:outline-none focus:border-ds-tertiary tabular-nums"
          />
        </div>
      </div>

      <div className="flex items-center justify-between gap-4 pt-1">
        <p className="text-13 text-ds-on-surface"><span className="font-semibold">{shareText}</span></p>
        <div className="flex gap-2 shrink-0">
          <Button variant="subtle" size="auto" onClick={() => { void copyShare() }} className="px-3 py-1.5 text-xs font-semibold rounded-lg gap-1.5">
            <Copy className="w-3.5 h-3.5" aria-hidden="true" />요약 복사
          </Button>
          <Button variant="subtle" size="auto" onClick={downloadScript} disabled={!device || candidates.length === 0} className="px-3 py-1.5 text-xs font-semibold rounded-lg gap-1.5">
            <FileCode2 className="w-3.5 h-3.5" aria-hidden="true" />삭제 명령 다운로드
          </Button>
        </div>
      </div>
    </div>
  )
}
