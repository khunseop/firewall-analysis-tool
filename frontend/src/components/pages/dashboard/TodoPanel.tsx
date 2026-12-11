import { Link, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { PencilLine, Workflow, CalendarClock } from 'lucide-react'
import { getPendingSummary } from '@/api/policyBuilder'
import { listAnalysisProjects } from '@/api/analysisProjects'
import { getDeletionWorkflowConfig } from '@/api/settings'
import { queryKeys } from '@/api/queryKeys'
import { useDeviceStore } from '@/store/deviceStore'
import { formatRelativeTime } from '@/lib/utils'
import { expiringExceptions, EXCEPTION_SOON_DAYS } from './todoModel'

const ROW_LIMIT = 6
const CHIP = 'inline-flex items-center gap-1.5 px-2 py-1 rounded-md border border-ds-outline-variant/30 bg-white text-11 text-ds-on-surface hover:bg-ds-surface-container-low transition-colors'

/**
 * "내 할 일" — 장비 상태(위 패널)와 별개로, 사람이 시작해 놓고 끝내지 않은 일을 모은다.
 * 반영하지 않은 편집모드 변경 계획, 끝나지 않은 삭제 워크플로우, 기간이 끝나 가는 예외.
 * 할 일이 없으면 패널을 그리지 않는다 — 대시보드가 늘 조용히 비어 있도록.
 */
export function TodoPanel() {
  const navigate = useNavigate()
  const setSelectedIds = useDeviceStore((s) => s.setSelectedIds)

  const pending = useQuery({ queryKey: queryKeys.policyBuilderPendingSummary, queryFn: getPendingSummary })
  const projects = useQuery({
    queryKey: queryKeys.analysisProjects('deletion_workflow'),
    queryFn: () => listAnalysisProjects('deletion_workflow'),
  })
  const dwConfig = useQuery({ queryKey: queryKeys.deletionWorkflowConfig, queryFn: getDeletionWorkflowConfig })

  const plans = pending.data ?? []
  const openProjects = (projects.data ?? []).filter((p) => p.status !== 'completed')
  const exceptions = expiringExceptions(dwConfig.data?.config)
  const expiredCount = exceptions.filter((e) => e.daysLeft < 0).length

  if (plans.length === 0 && openProjects.length === 0 && exceptions.length === 0) return null

  const openPlans = (deviceId: number) => {
    setSelectedIds([deviceId])
    navigate('/policies')
  }

  return (
    <section aria-label="내 할 일" className="card rounded-xl shrink-0 overflow-hidden">
      <div className="px-4 py-2.5 border-b border-ds-outline-variant/10">
        <span className="text-13 font-semibold text-ds-on-surface">끝나지 않은 일</span>
      </div>
      <ul className="divide-y divide-ds-outline-variant/8">
        {plans.length > 0 && (
          <li className="px-4 py-2.5 flex items-start gap-3">
            <div className="flex items-center gap-1.5 w-56 shrink-0 pt-1 text-ds-on-surface-variant">
              <PencilLine className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              <span className="text-xs font-semibold text-ds-on-surface">반영 안 한 변경 계획</span>
              <span className="text-11 tabular-nums">{plans.length}대</span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 min-w-0">
              {plans.slice(0, ROW_LIMIT).map((p) => (
                <button key={p.device_id} type="button" onClick={() => openPlans(p.device_id)} className={CHIP}
                  aria-label={`${p.device_name} 변경 계획 열기`}>
                  <span className="font-mono font-semibold">{p.device_name}</span>
                  <span className="text-ds-on-surface-variant">
                    {[p.mine > 0 ? `내 변경 ${p.mine}건` : '', p.others > 0 ? `다른 사람 ${p.others}건` : ''].filter(Boolean).join(' · ')}
                  </span>
                </button>
              ))}
            </div>
          </li>
        )}
        {openProjects.length > 0 && (
          <li className="px-4 py-2.5 flex items-start gap-3">
            <div className="flex items-center gap-1.5 w-56 shrink-0 pt-1 text-ds-on-surface-variant">
              <Workflow className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              <span className="text-xs font-semibold text-ds-on-surface">진행 중인 삭제 워크플로우</span>
              <span className="text-11 tabular-nums">{openProjects.length}개</span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 min-w-0">
              {openProjects.slice(0, ROW_LIMIT).map((p) => (
                <Link key={p.id} to={`/analysis/projects/deletion_workflow/${p.id}`} className={CHIP}>
                  <span className="font-semibold">{p.name}</span>
                  <span className="text-ds-on-surface-variant">
                    {p.device_name}
                    {p.has_running_task ? ' · 단계 실행 중' : p.last_worker ? ` · ${p.last_worker} ${formatRelativeTime(p.last_worked_at)}` : ' · 아직 실행 안 함'}
                  </span>
                </Link>
              ))}
              {openProjects.length > ROW_LIMIT && (
                <Link to="/analysis/projects/deletion_workflow" className="px-2 py-1 text-11 font-semibold text-ds-tertiary rounded-md hover:bg-ds-tertiary/10">
                  {openProjects.length}개 모두 보기
                </Link>
              )}
            </div>
          </li>
        )}
        {exceptions.length > 0 && (
          <li className="px-4 py-2.5 flex items-start gap-3">
            <div className={`flex items-center gap-1.5 w-56 shrink-0 pt-1 ${expiredCount > 0 ? 'text-status-warn' : 'text-ds-on-surface-variant'}`}>
              <CalendarClock className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              <span className={`text-xs font-semibold ${expiredCount > 0 ? '' : 'text-ds-on-surface'}`}>예외 기간 확인</span>
              <span className="text-11 tabular-nums">{exceptions.length}건</span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 min-w-0">
              {exceptions.slice(0, ROW_LIMIT).map((e, i) => (
                <span key={`${e.category}-${e.value}-${i}`} className="inline-flex items-center gap-1.5 px-2 py-1 rounded-md bg-ds-surface-container-low text-11">
                  <span className="text-ds-on-surface-variant">{e.category}</span>
                  <span className="font-mono font-semibold text-ds-on-surface">{e.value}</span>
                  <span className={e.daysLeft < 0 ? 'text-status-warn font-semibold' : 'text-ds-on-surface-variant'}>
                    {e.daysLeft < 0 ? `${e.until} 만료됨` : e.daysLeft === 0 ? '오늘 만료' : `${e.daysLeft}일 남음`}
                  </span>
                </span>
              ))}
              <Link to="/settings?tab=deletion_workflow" className="px-2 py-1 text-11 font-semibold text-ds-tertiary rounded-md hover:bg-ds-tertiary/10">
                설정에서 정리·연장
              </Link>
              <span className="w-full text-11 text-ds-on-surface-muted">
                만료됐거나 {EXCEPTION_SOON_DAYS}일 안에 끝나는 삭제 워크플로우 예외입니다. 만료된 예외는 실행할 때 적용되지 않습니다.
              </span>
            </div>
          </li>
        )}
      </ul>
    </section>
  )
}
