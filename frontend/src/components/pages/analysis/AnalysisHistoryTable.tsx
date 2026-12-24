import { Link, useNavigate } from 'react-router-dom'
import { RotateCcw, Trash2 } from 'lucide-react'
import type { AnalysisTaskListItem } from '@/api/analysis'
import type { AnalysisProject } from '@/api/analysisProjects'
import { formatDate } from '@/lib/utils'
import { AnalysisStatus } from './StatusBadge'
import { PROJECT_MODULES } from '../analysis-modules'
import { describeTaskParams, describeTaskResult, formatDuration, isActiveTask } from './analysisModel'
import type { HistoryRow } from './useAnalysisHistory'

const TH = 'text-left py-2 px-3 font-semibold text-ds-on-surface-variant text-11'

/** 실행 시각을 짧게 — 올해면 "12-11 22:27", 아니면 연도까지. 전체 시각은 마우스를 올리면 보인다 */
function shortDateTime(iso: string): string {
  const d = new Date(iso)
  const p = (n: number) => String(n).padStart(2, '0')
  const md = `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
  return d.getFullYear() === new Date().getFullYear() ? md : `${d.getFullYear()}-${md}`
}

// 줄 동작은 마우스를 올리거나 키보드로 줄 안에 들어왔을 때만 보인다(터치 화면에서는 항상)
const ROW_ACTIONS = 'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 [@media(hover:none)]:opacity-100 transition-opacity'

/** 프로젝트 '기준' 칸 — 기준일을 쓰는 모듈만(미설정이면 작업 당일 기준). */
function projectBasis(p: AnalysisProject) {
  if (!PROJECT_MODULES.find((m) => m.type === p.module_type)?.usesReferenceDate) {
    return <span aria-label="기준 없음">—</span>
  }
  return p.reference_date ? `기준일 ${p.reference_date}` : '기준일 당일'
}

const RESULT_TONE = {
  running: 'text-ds-tertiary', failure: 'text-ds-error', zero: 'text-status-ok font-semibold',
  count: 'text-ds-on-surface font-semibold', unknown: 'text-ds-on-surface-variant',
} as const

/**
 * 분석 이력 표 — 분석 실행과 프로젝트(여러 단계로 진행하는 분석)를 구분 없이 한 목록에 둔다.
 * 결과 칸은 "진행 중 / 실패 / 정상 완료 0건 / N건"을 서로 다른 문구로, 프로젝트는 마지막 작업 시각을 보여준다.
 */
export function AnalysisHistoryTable({
  rows, onRerun, onDelete,
}: {
  rows: HistoryRow[]
  onRerun: (task: AnalysisTaskListItem) => void
  onDelete: (row: HistoryRow) => void
}) {
  const navigate = useNavigate()
  return (
    <table className="w-full text-13 border-collapse">
      <thead>
        <tr className="border-b border-ds-outline-variant/20">
          <th scope="col" className={`${TH} w-24`}>상태</th>
          <th scope="col" className={TH}>종류</th>
          <th scope="col" className={TH}>장비</th>
          <th scope="col" className={TH} title="분석을 실행할 때 사용한 기준입니다. '기록 없음'은 기준을 저장하기 전에 실행된 이력이고, '—'는 기준이 없는 분석입니다.">기준</th>
          <th scope="col" className={TH}>결과</th>
          <th scope="col" className={`${TH} w-32`}>실행 시각</th>
          <th scope="col" className={`${TH} w-24`}>실행자</th>
          <th scope="col" className={`${TH} w-32`}><span className="sr-only">작업</span></th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const quick = row.kind === 'quick' ? (row.raw as AnalysisTaskListItem) : null
          const project = row.kind === 'project' ? (row.raw as AnalysisProject) : null
          const result = quick ? describeTaskResult(quick) : null
          const duration = quick ? formatDuration(quick.started_at, quick.completed_at) : null
          const busy = quick ? isActiveTask(quick) : false
          const basis = quick ? describeTaskParams(quick) : null
          return (
            <tr
              key={row.id}
              onClick={() => navigate(row.href)}
              className="group border-b border-ds-outline-variant/10 hover:bg-black/[0.02] focus-within:bg-ds-tertiary/[0.04] cursor-pointer align-top"
            >
              <td className="py-2.5 px-3"><AnalysisStatus meta={row.status} /></td>
              <td className="py-2.5 px-3">
                <Link to={row.href} onClick={(e) => e.stopPropagation()} className="text-13 font-semibold text-ds-tertiary hover:underline">
                  {row.typeLabel}
                </Link>
                {project && (
                  <div className="text-11 text-ds-on-surface-variant mt-0.5">
                    {row.title}
                    {project.memo && <div className="truncate max-w-xs" title={project.memo}>{project.memo}</div>}
                  </div>
                )}
              </td>
              <td className="py-2.5 px-3">
                <div className="font-mono text-xs font-semibold text-ds-on-surface">{row.deviceName}</div>
                <div className="font-mono text-11 text-ds-on-surface-variant">{row.deviceIp}</div>
              </td>
              <td className="py-2.5 px-3 text-xs text-ds-on-surface-variant">
                {quick ? (basis === '기준 없음' ? <span title="이 분석은 기준 설정이 없습니다" aria-label="기준 없음">—</span> : basis)
                  : projectBasis(project!)}
              </td>
              <td className="py-2.5 px-3 text-xs">
                {result
                  ? <span className={`${RESULT_TONE[result.kind]} break-words`}>{result.text}</span>
                  : <span className="text-ds-on-surface-variant">
                      {project?.last_worked_at ? <span title={formatDate(project.last_worked_at)}>마지막 작업 {shortDateTime(project.last_worked_at)}</span> : '아직 실행 안 함'}
                    </span>}
              </td>
              <td className="py-2.5 px-3 text-xs text-ds-on-surface-variant tabular-nums">
                <div title={formatDate(row.timestamp)}>{shortDateTime(row.timestamp)}</div>
                {duration && <div className="text-11">소요 {duration}</div>}
              </td>
              <td className="py-2.5 px-3 text-xs text-ds-on-surface-variant">{quick ? (quick.requested_by_username ?? '—') : (project?.last_worker ?? project?.started_by ?? '—')}</td>
              <td className="py-2.5 px-3">
                <div className={`flex items-center justify-end gap-0.5 ${ROW_ACTIONS}`}>
                  {quick && !busy && (
                    <button
                      type="button"
                      onClick={(e) => { e.stopPropagation(); onRerun(quick) }}
                      aria-label={`${row.typeLabel} ${row.deviceName} 같은 설정으로 다시 실행`}
                      className="flex items-center gap-1 h-7 px-2 rounded-lg whitespace-nowrap text-xs font-semibold text-ds-on-surface-variant hover:text-ds-tertiary hover:bg-ds-tertiary/10 transition-colors"
                    >
                      <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />재실행
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={(e) => { e.stopPropagation(); onDelete(row) }}
                    disabled={busy}
                    aria-label={busy ? `${row.typeLabel} ${row.deviceName}: 진행 중에는 삭제할 수 없습니다` : `${row.typeLabel} ${row.deviceName} 삭제`}
                    title={busy ? '진행 중에는 삭제할 수 없습니다' : undefined}
                    className="inline-flex items-center justify-center w-7 h-7 rounded-lg text-ds-on-surface-variant hover:text-ds-error hover:bg-ds-error/10 disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
                  >
                    <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                  </button>
                </div>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
