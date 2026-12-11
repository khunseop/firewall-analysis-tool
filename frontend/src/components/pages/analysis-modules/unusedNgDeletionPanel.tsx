import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { Copy, FileCode2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { saveBlob } from '@/api/client'
import type { ResultPanelProps } from './types'
import {
  ELAPSED_THRESHOLDS, NEVER_HIT_UNUSED_DAYS, buildDeleteScript, isBaseTarget, isUnused, toNumber, usageLabel,
} from './unusedNgCandidates'

/** 미사용 NG 정책 결과에서 삭제 후보를 조건별로 미리 세어 보고, 고른 조건으로 표·Excel·삭제 명령을 만든다. */
export function UnusedNgDeletionPanel({ results, device, onFilteredChange }: ResultPanelProps) {
  const [minElapsed, setMinElapsed] = useState<number>(90)
  const [minUnusedDays, setMinUnusedDays] = useState<number>(NEVER_HIT_UNUSED_DAYS)
  const [applied, setApplied] = useState(false)
  const isPaloAlto = device?.vendor?.toLowerCase() === 'paloalto'
  const multiVsys = (device?.multi_vsys ?? '').toLowerCase()
  // 기본값은 장비 multi-vsys 값(on이면 포함). 사용자가 직접 바꾸면 그 값을 쓴다.
  const [includeVsysOverride, setIncludeVsysOverride] = useState<boolean | null>(null)
  const includeVsys = includeVsysOverride ?? multiVsys === 'on'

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
    const content = buildDeleteScript(candidates, device, condition, includeVsys)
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
        <label className="flex items-center gap-2 text-xs text-ds-on-surface cursor-pointer shrink-0">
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
                className={`px-3 py-1.5 rounded-md text-xs border tabular-nums ${minElapsed === t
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
        <div className="flex items-center gap-2 shrink-0">
          {isPaloAlto && (
            <label
              className="flex items-center gap-1.5 text-xs text-ds-on-surface cursor-pointer mr-1"
              title={multiVsys === 'on' || multiVsys === 'off' ? `장비 multi-vsys: ${multiVsys}` : '장비 multi-vsys 값 미확인 — 장비 정보에서 확인하세요'}
            >
              <input type="checkbox" checked={includeVsys} onChange={(e) => setIncludeVsysOverride(e.target.checked)} />
              명령에 vsys 포함{multiVsys !== 'on' && multiVsys !== 'off' ? ' (장비 값 미확인)' : ''}
            </label>
          )}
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
