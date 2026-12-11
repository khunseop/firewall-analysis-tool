import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { History, Loader2, RotateCcw } from 'lucide-react'
import { getDeletionWorkflowConfigHistory, getDeletionWorkflowConfigVersion, type DwConfigVersion } from '@/api/settings'
import { queryKeys } from '@/api/queryKeys'
import { pathLabel, sectionLabel } from './dwConfigLabels'

function formatSavedAt(iso: string) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function summaryText(v: DwConfigVersion) {
  if (v.restored_from) return `v${v.restored_from} 설정으로 되돌림`
  const labels = [...new Set(v.summary.map(sectionLabel))]
  return labels.length ? labels.join(' · ') : '바뀐 값 없음'
}

/** 저장할 때마다 남는 버전 목록. 버전을 펼치면 지금 설정과 다른 항목을 보여 주고 그 버전으로 되돌릴 수 있다. */
export function DwConfigHistory({ onRestore, restoring, latestIsCurrent }: {
  onRestore: (version: number) => void
  restoring: number | null
  /** 저장된 설정이 손상됐으면 최신 버전도 '현재'가 아니라 되돌릴 대상이다 */
  latestIsCurrent: boolean
}) {
  const [open, setOpen] = useState<number | null>(null)
  const { data: history = [], isLoading, isError, refetch } = useQuery({
    queryKey: queryKeys.deletionWorkflowConfigHistory,
    queryFn: getDeletionWorkflowConfigHistory,
  })
  const detail = useQuery({
    queryKey: queryKeys.deletionWorkflowConfigVersion(open ?? 0),
    queryFn: () => getDeletionWorkflowConfigVersion(open as number),
    enabled: open !== null,
  })

  if (isLoading) return <p className="text-xs text-ds-on-surface-variant">이력을 불러오는 중…</p>
  if (isError) {
    return (
      <p role="alert" className="text-xs text-ds-error">
        변경 이력을 불러오지 못했습니다.{' '}
        <button type="button" onClick={() => refetch()} className="font-semibold underline">다시 시도</button>
      </p>
    )
  }
  if (history.length === 0) {
    return (
      <div className="flex items-center gap-2.5 rounded-lg border border-dashed border-ds-outline-variant/40 px-4 py-4 text-xs text-ds-on-surface-variant">
        <History className="w-4 h-4 shrink-0" />
        아직 저장된 버전이 없습니다. 처음 저장하면 여기부터 기록이 남습니다.
      </div>
    )
  }

  return (
    <ol className="rounded-lg border border-ds-outline-variant/15 divide-y divide-ds-outline-variant/10 overflow-hidden">
      {history.map((v, idx) => {
        const expanded = open === v.version
        const changed = expanded ? detail.data?.changed_paths ?? [] : []
        return (
          <li key={v.version} className={expanded ? 'bg-ds-surface-container-low/40' : ''}>
            <div className="flex items-center gap-3 px-4 py-2.5">
              <span className="w-10 shrink-0 text-xs font-semibold tabular-nums text-ds-on-surface">v{v.version}</span>
              <div className="min-w-0 flex-1">
                <p className="text-xs text-ds-on-surface truncate">{summaryText(v)}</p>
                <p className="mt-0.5 text-11 text-ds-on-surface-variant tabular-nums">
                  {formatSavedAt(v.saved_at)} · {v.saved_by}
                </p>
              </div>
              {idx === 0 && latestIsCurrent ? (
                <span className="shrink-0 rounded-full bg-status-ok-bg px-2 py-0.5 text-11 font-semibold text-status-ok">현재</span>
              ) : (
                <button
                  type="button"
                  onClick={() => setOpen(expanded ? null : v.version)}
                  aria-expanded={expanded}
                  className="shrink-0 px-2.5 py-1 text-11 font-medium text-ds-on-surface-variant rounded-lg border border-ds-outline-variant/30 hover:bg-white hover:text-ds-on-surface transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40"
                >
                  {expanded ? '닫기' : '지금과 비교'}
                </button>
              )}
            </div>
            {expanded && (
              <div className="px-4 pb-3 pl-[4.25rem] space-y-2.5">
                {detail.isLoading ? (
                  <p className="text-11 text-ds-on-surface-variant">비교하는 중…</p>
                ) : detail.isError ? (
                  <p className="text-11 text-ds-error">이 버전을 불러오지 못했습니다.</p>
                ) : changed.length === 0 ? (
                  <p className="text-11 text-ds-on-surface-variant">지금 설정과 같습니다.</p>
                ) : (
                  <div>
                    <p className="text-11 font-semibold text-ds-on-surface-variant">되돌리면 바뀌는 항목 {changed.length}개</p>
                    <ul className="mt-1 flex flex-wrap gap-1">
                      {changed.slice(0, 30).map((p) => (
                        <li key={p} className="rounded bg-white px-1.5 py-0.5 text-11 text-ds-on-surface border border-ds-outline-variant/20">{pathLabel(p)}</li>
                      ))}
                      {changed.length > 30 && <li className="px-1.5 py-0.5 text-11 text-ds-on-surface-variant">외 {changed.length - 30}개</li>}
                    </ul>
                  </div>
                )}
                <button
                  type="button"
                  onClick={() => onRestore(v.version)}
                  disabled={restoring !== null || changed.length === 0}
                  className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-ds-tertiary bg-white border border-ds-tertiary/30 rounded-lg hover:bg-ds-tertiary/5 disabled:opacity-40 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40"
                >
                  {restoring === v.version ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
                  v{v.version}으로 되돌리기
                </button>
              </div>
            )}
          </li>
        )
      })}
    </ol>
  )
}
