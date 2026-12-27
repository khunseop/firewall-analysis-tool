import { useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertCircle, Loader2, Zap, RotateCcw, Square, CalendarDays, Pencil, X, Check, PackageCheck, Pause, AlertTriangle, ChevronDown, ChevronUp } from 'lucide-react'
import { runProjectExtract, resetAllProjectFiles, clearProjectOutputs, completeProject, startProjectAutoRun, stopProjectAutoRun } from '@/api/deletionWorkflow'
import { getAnalysisProject, updateAnalysisProject, getProjectPipelineTaskResult, waitForPipelineTask, type AnalysisProjectDetail, type ProjectFileState } from '@/api/analysisProjects'
import { getDevice, syncAll, getSyncStatus } from '@/api/devices'
import { queryKeys } from '@/api/queryKeys'
import { PHASE1_TASKS, PHASE2_TASKS, PHASE3_TASKS, EXECUTION_ORDER, ALL_TASK_META, triggerDownload, hasOutput, isSkipped, getExternalFile, getDownstreamTaskIds } from './deletion-workflow/taskMeta'
import { TaskCard } from './deletion-workflow/TaskCard'
import { Task0Section } from './deletion-workflow/Task0Section'
import { PageHeader } from '@/components/shared/PageHeader'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useConfirm } from '@/components/shared/ConfirmDialog'
import { formatDate } from '@/lib/utils'
import type { TaskMeta } from './deletion-workflow/taskMeta'
import { AnalysisStatus } from './analysis/StatusBadge'
import { statusMetaOf } from './analysis/analysisModel'

export default function DeletionWorkflowDetailPage() {
  const { id } = useParams<{ id: string }>()
  const qc = useQueryClient()
  const projectId = Number(id)

  // 자동실행 상태 — Task 0(데이터 추출)만 이 화면에서 실행하고, 나머지 단계는 서버 자동실행(project.auto_run)이 이어서 실행한다
  const autoRunRef = useRef(false)
  const [localAutoRunning, setLocalAutoRunning] = useState(false)
  const [autoRunCurrentTaskId, setAutoRunCurrentTaskId] = useState<number | null>(null)

  // 태스크별 타이밍 (자동실행 기준; 수동 실행은 TaskCard 내부 로컬 state)
  const [taskTimings, setTaskTimings] = useState<
    Record<number, { startedAt: number; completedAt?: number }>
  >({})

  // 초기화 확인
  const { confirm, ConfirmDialogElement } = useConfirm()
  const [resetting, setResetting] = useState(false)

  // 완료 처리
  const [completing, setCompleting] = useState(false)

  // 동기화 확인 모달
  const [syncConfirm, setSyncConfirm] = useState<{
    lastSyncDate: string | null
    refDate: string
    onSyncAndProceed: () => Promise<void>
    onSkip: () => Promise<void>
    onCancel: () => void
  } | null>(null)
  const [syncing, setSyncing] = useState(false)

  // 기준일 인라인 편집
  const [editingRefDate, setEditingRefDate] = useState(false)
  const [refDateInput, setRefDateInput] = useState('')

  const { data: project, isLoading, error } = useQuery<AnalysisProjectDetail>({
    queryKey: queryKeys.analysisProject(projectId),
    queryFn: () => getAnalysisProject(projectId),
    staleTime: 5_000,
    // 서버에서 단계가 실행 중이면(새로고침했거나 다른 사용자가 실행한 경우 포함) 끝날 때까지 주기적으로 갱신
    refetchInterval: (q) => (q.state.data?.running_task || q.state.data?.auto_run?.active ? 2_000 : false),
  })

  const serverAutoRun = project?.auto_run ?? null
  const autoRunning = localAutoRunning || !!serverAutoRun?.active
  // 업로드가 끝났으면 '파일 업로드 필요' 표시를 거둔다
  const blockedId = serverAutoRun?.blocked_task_id ?? null
  const autoRunBlockedAt = !autoRunning && blockedId !== null && !getExternalFile(project?.files ?? [], blockedId, 'external_1')
    ? blockedId : null

  // 서버 자동실행이 끝나면(이 화면에서 시작하지 않았어도) 결과를 알린다
  const prevServerActive = useRef(false)
  useEffect(() => {
    const active = !!serverAutoRun?.active
    if (prevServerActive.current && !active && serverAutoRun) {
      const nameOf = (id: number | null) => ALL_TASK_META.find((t) => t.id === id)?.name ?? `Task ${id}`
      if (serverAutoRun.error) toast.error(`자동실행 중단 — ${nameOf(serverAutoRun.failed_task_id)} 실패: ${serverAutoRun.error}`)
      else if (serverAutoRun.blocked_task_id !== null) toast.info(`${nameOf(serverAutoRun.blocked_task_id)}: 필요한 파일을 업로드한 뒤 자동실행을 다시 누르세요.`)
      else if (serverAutoRun.stopped) toast.info('자동실행을 중지했습니다.')
      else toast.success('자동실행이 끝났습니다.')
    }
    prevServerActive.current = active
  }, [serverAutoRun])

  // 이 브라우저의 자동실행이 아니어도 서버에서 실행 중인 단계를 진행 중으로 표시한다
  const remoteRun = autoRunCurrentTaskId === null ? (project?.running_task ?? null) : null
  const shownCurrentTaskId = autoRunCurrentTaskId ?? remoteRun?.pipeline_task_id ?? null
  const shownTimings =
    remoteRun?.pipeline_task_id != null && remoteRun.started_at
      ? { ...taskTimings, [remoteRun.pipeline_task_id]: { startedAt: new Date(remoteRun.started_at).getTime() } }
      : taskTimings

  const refresh = () => qc.invalidateQueries({ queryKey: queryKeys.analysisProject(projectId) })

  // 태스크 실행 응답을 즉시 캐시에 반영 (진행률 바가 refetch를 기다리지 않고 바로 갱신되도록)
  const applyTaskOutputs = (result: { task_id: number; outputs: { slot: string; filename: string }[] }) => {
    qc.setQueryData(
      queryKeys.analysisProject(projectId),
      (old: AnalysisProjectDetail | undefined) => {
        if (!old) return old
        const newFiles: ProjectFileState[] = result.outputs.map((o) => ({
          task_id: result.task_id,
          slot: o.slot,
          filename: o.filename,
          created_at: new Date().toISOString(),
        }))
        const existing = (old.files ?? []).filter(
          (f) => !(f.task_id === result.task_id && newFiles.some((nf) => nf.slot === f.slot)),
        )
        return { ...old, files: [...existing, ...newFiles] }
      },
    )
  }

  const refDateMutation = useMutation({
    mutationFn: (date: string | null) => updateAnalysisProject(projectId, { reference_date: date }),
    onSuccess: (data) => {
      qc.setQueryData(
        queryKeys.analysisProject(projectId),
        (old: AnalysisProjectDetail | undefined) =>
          old ? { ...old, reference_date: data.reference_date } : old,
      )
      qc.invalidateQueries({ queryKey: queryKeys.analysisProjects('deletion_workflow') })
      toast.success(data.reference_date ? `기준일이 ${data.reference_date}로 설정되었습니다.` : '기준일이 해제되었습니다.')
      setEditingRefDate(false)
    },
    onError: (e: Error) => toast.error(e.message),
  })

  const handleRefDateSave = () => {
    refDateMutation.mutate(refDateInput || null)
  }

  const handleRefDateEdit = () => {
    setRefDateInput(project?.reference_date ?? '')
    setEditingRefDate(true)
  }

  // ── 동기화 날짜 확인 ─────────────────────────────────────────────────────
  // 기준일과 마지막 동기화 날짜가 다르면 확인 다이얼로그를 표시하고 결과(skip/sync/cancel)를 반환

  const askSyncDecision = (lastSyncDate: string | null, refDate: string, deviceId: number) =>
    new Promise<'sync' | 'skip' | 'cancel'>((resolve) => {
      setSyncConfirm({
        lastSyncDate,
        refDate,
        onSyncAndProceed: async () => {
          setSyncConfirm(null)
          setSyncing(true)
          try {
            toast.info('정책 동기화를 시작합니다...')
            await syncAll(deviceId)
            for (let i = 0; i < 120; i++) {
              await new Promise((r) => setTimeout(r, 3000))
              const status = await getSyncStatus(deviceId).catch(() => null)
              if (!status) {
                toast.warning('동기화 상태를 확인하지 못했습니다 — 동기화 완료 여부와 관계없이 진행합니다.')
                break
              }
              if (status.last_sync_status === 'success') {
                toast.success('동기화 완료')
                break
              }
              if (status.last_sync_status === 'failure') {
                toast.error('동기화 실패 — 그냥 진행합니다.')
                break
              }
            }
          } catch (e: unknown) {
            toast.error(`동기화 오류: ${(e as Error).message}`)
          } finally {
            setSyncing(false)
          }
          resolve('sync')
        },
        onSkip: async () => {
          setSyncConfirm(null)
          resolve('skip')
        },
        // 취소도 resolve해야 자동실행이 '실행 중'으로 멈춰 있지 않는다
        onCancel: () => {
          setSyncConfirm(null)
          resolve('cancel')
        },
      })
    })

  const checkSync = async (projectRef: AnalysisProjectDetail): Promise<boolean> => {
    let device
    try {
      device = await getDevice(projectRef.device_id)
    } catch {
      return true // 장비 조회 실패 시 그냥 진행
    }
    const lastSyncDate = device.last_sync_at ? device.last_sync_at.substring(0, 10) : null
    const refDate = projectRef.reference_date || new Date().toISOString().substring(0, 10)
    if (lastSyncDate === refDate) return true

    const decision = await askSyncDecision(lastSyncDate, refDate, projectRef.device_id)
    return decision !== 'cancel'
  }

  // ── 자동실행 ──────────────────────────────────────────────────────────────

  const startAutoRunFrom = async (fromTaskId?: number) => {
    autoRunRef.current = true
    setLocalAutoRunning(true)
    try {
      // Task 0: 처음부터 실행하는 경우에만 데이터 추출 포함 (동기화 확인 대화가 필요해 이 화면에서 실행)
      if (fromTaskId === undefined) {
        const cur = await getAnalysisProject(projectId).catch(() => null)
        if (cur && !hasOutput(cur.files ?? [], 0)) {
          if (!(await checkSync(cur))) return
          setTaskTimings((prev) => ({ ...prev, 0: { startedAt: Date.now() } }))
          setAutoRunCurrentTaskId(0)
          try {
            const runResp = await runProjectExtract(projectId)
            const task = await waitForPipelineTask(runResp.analysis_task_id)
            if (task.task_status === 'failure') throw new Error(task.error_message || '데이터 추출 실패')
            const result = await getProjectPipelineTaskResult(projectId, runResp.analysis_task_id)
            setTaskTimings((prev) => ({ ...prev, 0: { ...prev[0], completedAt: Date.now() } }))
            applyTaskOutputs(result)
          } catch (e: unknown) {
            toast.error(`데이터 추출 실패: ${(e as Error).message}`)
            return
          } finally {
            setAutoRunCurrentTaskId(null)
          }
        }
        if (!autoRunRef.current) return
      }
      // 나머지 단계는 서버가 이어서 실행 — 이 화면을 닫거나 새로고침해도 계속된다
      await startProjectAutoRun(projectId, fromTaskId)
      toast.info('자동실행을 시작했습니다. 화면을 닫아도 서버에서 계속 진행됩니다.')
    } catch (e: unknown) {
      toast.error((e as Error).message)
    } finally {
      autoRunRef.current = false
      setLocalAutoRunning(false)
      refresh()
    }
  }

  const stopAutoRun = async () => {
    autoRunRef.current = false
    if (serverAutoRun?.active) {
      try {
        await stopProjectAutoRun(projectId)
        toast.info('지금 단계가 끝나면 자동실행을 멈춥니다.')
      } catch (e: unknown) {
        toast.error(`자동실행 중지 요청 실패: ${(e as Error).message}`)
      }
      refresh()
    }
  }

  // ── 재실행 전 이후 태스크 초기화 ────────────────────────────────────────────

  const handleWillRerun = async (taskId: number) => {
    const downstreamIds = getDownstreamTaskIds(taskId)
    if (downstreamIds.length === 0) return
    // 실패를 삼키면 화면에서만 지워지고 서버엔 이전 결과가 남아, 이후 단계가 다시 실행되지 않고
    // 옛 결과가 그대로 쓰인다 — 실패하면 재실행을 멈추고 알린다(호출부가 토스트로 표시).
    try {
      await clearProjectOutputs(projectId, downstreamIds)
    } catch (e: unknown) {
      throw new Error(`이후 단계 결과를 지우지 못해 재실행을 멈췄습니다: ${(e as Error).message}`)
    }
    // 즉시 캐시에서 이후 태스크 output 파일 제거 (UI 즉각 반영)
    qc.setQueryData(
      queryKeys.analysisProject(projectId),
      (old: AnalysisProjectDetail | undefined) => {
        if (!old) return old
        return {
          ...old,
          files: (old.files ?? []).filter(
            (f) => !(downstreamIds.includes(f.task_id) && f.slot.startsWith('output_')),
          ),
        }
      },
    )
  }

  // ── 출력파일 교체 후 이후 재실행 ────────────────────────────────────────────

  const handleOutputReplaced = async (taskId: number) => {
    const downstreamIds = getDownstreamTaskIds(taskId)
    if (downstreamIds.length > 0) {
      try {
        await clearProjectOutputs(projectId, downstreamIds)
      } catch (e: unknown) {
        toast.error(`이후 단계 결과를 지우지 못해 자동 재실행을 멈췄습니다: ${(e as Error).message}`)
        refresh()
        return
      }
    }
    refresh()
    // 이후 자동실행 시작
    const nextIdx = EXECUTION_ORDER.indexOf(taskId) + 1
    if (nextIdx < EXECUTION_ORDER.length) {
      startAutoRunFrom(EXECUTION_ORDER[nextIdx])
    }
  }

  // ── 전체 초기화 ──────────────────────────────────────────────────────────

  const handleReset = async () => {
    const ok = await confirm({
      title: '출력 초기화',
      description: '이 프로젝트의 모든 파일을 삭제합니다. 단계 출력과 직접 올린 파일(GSAMS, MIS CSV 등)이 모두 포함되며 되돌릴 수 없습니다.',
      confirmLabel: '초기화',
      variant: 'destructive',
    })
    if (!ok) return
    setResetting(true)
    try {
      const res = await resetAllProjectFiles(projectId)
      toast.success(`초기화 완료 — ${res.deleted}개 파일 삭제`)
      refresh()
    } catch (e: unknown) {
      toast.error((e as Error).message)
    } finally {
      setResetting(false)
    }
  }

  // ── 완료 처리 ────────────────────────────────────────────────────────────

  const handleComplete = async () => {
    setCompleting(true)
    try {
      const { blob, filename } = await completeProject(projectId)
      triggerDownload(blob, filename)
      qc.invalidateQueries({ queryKey: queryKeys.analysisProject(projectId) })
      qc.invalidateQueries({ queryKey: queryKeys.analysisProjects('deletion_workflow') })
      toast.success('프로젝트 완료 — 결과파일이 저장되었습니다.')
    } catch (e: unknown) {
      toast.error((e as Error).message)
    } finally {
      setCompleting(false)
    }
  }

  // ── 렌더링 ──────────────────────────────────────────────────────────────

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-full text-sm text-ds-on-surface-variant">
        <Loader2 className="w-4 h-4 animate-spin mr-2" /> 로딩 중...
      </div>
    )
  }

  if (error || !project) {
    return (
      <div className="flex items-center justify-center h-full gap-2 text-sm text-ds-error">
        <AlertCircle className="w-4 h-4" /> 프로젝트를 불러올 수 없습니다.
      </div>
    )
  }

  const files = project.files ?? []
  const hasPeerIp = Boolean(project.device_vendor)

  // 진행률 계산 — MIS CSV 없이 건너뛴 단계도 끝난 것으로 센다
  const stepDone = (t: (typeof ALL_TASK_META)[number]) => hasOutput(files, t.id) || isSkipped(t, files)
  const phase1Done = PHASE1_TASKS.filter(stepDone).length
  const phase2Done = PHASE2_TASKS.filter(stepDone).length
  const phase3Done = PHASE3_TASKS.filter(stepDone).length

  // 지금 할 일: 데이터 추출 뒤, 아직 끝나지 않은 첫 단계 (MIS CSV를 안 올린 MIS 매핑은 선택이라 지나친다)
  const nextTaskId = !hasOutput(files, 0) ? null : EXECUTION_ORDER
    .map((id) => ALL_TASK_META.find((t) => t.id === id)!)
    .find((t) => !stepDone(t) && !(t.id === 5 && !getExternalFile(files, 5, 'external_1')))?.id ?? null
  const totalDone = phase1Done + phase2Done + phase3Done
  const totalTasks = PHASE1_TASKS.length + PHASE2_TASKS.length + PHASE3_TASKS.length
  const progressPct = Math.round((totalDone / totalTasks) * 100)

  // 자동실행 버튼 텍스트
  const autoRunBlockedMeta = autoRunBlockedAt !== null
    ? ALL_TASK_META.find((t) => t.id === autoRunBlockedAt)
    : null

  // 완료 버튼 표시 조건: task 14 또는 18에 output 파일이 존재
  const canComplete = project.status !== 'completed' &&
    (hasOutput(files, 14) || hasOutput(files, 18))

  const phases: { phase: 1 | 2 | 3; title: string; tasks: TaskMeta[]; done: number }[] = [
    { phase: 1, title: 'Phase 1 — 신청정보 처리', tasks: PHASE1_TASKS, done: phase1Done },
    { phase: 2, title: 'Phase 2 — 정책 분류·공지', tasks: PHASE2_TASKS, done: phase2Done },
    { phase: 3, title: 'Phase 3 — 자동연장예외 요청', tasks: PHASE3_TASKS, done: phase3Done },
  ]
  const taskName = (id: number | null) => ALL_TASK_META.find((t) => t.id === id)?.name ?? `Task ${id}`

  return (
    <div className="flex flex-col gap-5">
      {ConfirmDialogElement}
      <PageHeader
        title={project.name}
        back={{ to: '/analysis', label: '분석' }}
        description={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5 tabular-nums">
            <AnalysisStatus meta={statusMetaOf(project.status, 'project', project.has_running_task)} />
            <span>삭제 워크플로우</span>
            <span className="font-mono">{project.device_name} ({project.device_ip})</span>
            {editingRefDate ? (
              <span className="flex items-center gap-1">
                <CalendarDays className="w-3.5 h-3.5 text-status-warn shrink-0" aria-hidden="true" />
                <input
                  type="date"
                  autoFocus
                  aria-label="기준일"
                  value={refDateInput}
                  onChange={(e) => setRefDateInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') handleRefDateSave()
                    if (e.key === 'Escape') setEditingRefDate(false)
                  }}
                  className="text-xs border border-status-warn-line rounded px-1.5 py-0.5 focus:outline-none focus:ring-1 focus:ring-amber-400 bg-status-warn-bg"
                />
                <button
                  onClick={handleRefDateSave}
                  disabled={refDateMutation.isPending}
                  title="저장"
                  aria-label="기준일 저장"
                  className="p-0.5 rounded hover:bg-emerald-100 text-status-ok disabled:opacity-50"
                >
                  {refDateMutation.isPending ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                </button>
                <button
                  onClick={() => setEditingRefDate(false)}
                  title="취소"
                  aria-label="기준일 편집 취소"
                  className="p-0.5 rounded hover:bg-ds-surface-container text-ds-on-surface-variant"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
                {project.reference_date && (
                  <button
                    onClick={() => { setRefDateInput(''); refDateMutation.mutate(null) }}
                    className="text-11 text-ds-on-surface-muted hover:text-ds-error underline"
                  >
                    당일로
                  </button>
                )}
              </span>
            ) : (
              <button
                onClick={handleRefDateEdit}
                className="flex items-center gap-1 group hover:text-ds-on-surface"
                title="기준일 수정"
              >
                <CalendarDays className="w-3.5 h-3.5 text-status-warn shrink-0" aria-hidden="true" />
                {project.reference_date
                  ? <span className="text-status-warn font-medium">기준일 {project.reference_date}</span>
                  : <span>기준일 당일</span>}
                <Pencil className="w-3 h-3 text-ds-on-surface-muted opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100 transition-opacity" aria-hidden="true" />
              </button>
            )}
            {project.last_worked_at && (
              <span>마지막 작업 {formatDate(project.last_worked_at)}{project.last_worker ? ` · ${project.last_worker}` : ''}</span>
            )}
            {project.memo && <span>{project.memo}</span>}
          </span>
        }
        actions={
          <>
            {canComplete && (
              <Button variant="subtle" onClick={handleComplete} disabled={completing} title="결과파일을 받고 프로젝트를 완료로 표시합니다">
                {completing ? <Loader2 className="animate-spin" /> : <PackageCheck />} 완료 처리
              </Button>
            )}
            {autoRunning ? (
              <Button
                variant="subtle"
                onClick={stopAutoRun}
                disabled={!!serverAutoRun?.stopping}
                title={serverAutoRun?.active && serverAutoRun.started_by ? `${serverAutoRun.started_by}님이 시작한 자동실행 (서버에서 진행)` : undefined}
              >
                <Square /> {serverAutoRun?.stopping ? '중지 중…' : '자동실행 중지'}
              </Button>
            ) : (
              <Button
                onClick={() => startAutoRunFrom()}
                disabled={!!remoteRun}
                title={remoteRun ? '다른 단계가 실행 중입니다. 끝난 뒤에 실행하세요.' : '남은 단계를 순서대로 실행합니다'}
              >
                <Zap /> 자동실행
              </Button>
            )}
            <Button variant="ghost" onClick={handleReset} disabled={resetting} className="hover:text-ds-error">
              {resetting ? <Loader2 className="animate-spin" /> : <RotateCcw />} 초기화
            </Button>
          </>
        }
      />

      {/* 진행률 */}
      <div className="shrink-0 flex items-center gap-3">
        <div className="flex-1 h-1.5 bg-ds-outline-variant/20 rounded-full overflow-hidden">
          <div
            className="h-full bg-emerald-500 rounded-full transition-all duration-500"
            style={{ width: `${progressPct}%` }}
          />
        </div>
        <span className="text-11 font-medium text-ds-on-surface-variant whitespace-nowrap tabular-nums">
          {totalDone} / {totalTasks} 완료
        </span>
        {autoRunning && autoRunCurrentTaskId !== null && (
          <span className="text-11 text-ds-tertiary flex items-center gap-1 whitespace-nowrap">
            <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" />
            {taskName(autoRunCurrentTaskId)} 실행 중
          </span>
        )}
        {remoteRun && (
          <span className="text-11 text-ds-tertiary flex items-center gap-1 whitespace-nowrap">
            <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" />
            {remoteRun.requested_by_username ? `${remoteRun.requested_by_username}님이 ` : ''}
            {taskName(remoteRun.pipeline_task_id)} 실행 중
          </span>
        )}
        {!autoRunning && !remoteRun && autoRunBlockedMeta && (
          <span className="text-11 text-status-warn whitespace-nowrap flex items-center gap-1">
            <Pause className="w-3 h-3" aria-hidden="true" />{autoRunBlockedMeta.name} — 파일 업로드 필요
          </span>
        )}
        {!autoRunning && !remoteRun && serverAutoRun?.error && (
          <span className="text-11 text-status-danger truncate max-w-md flex items-center gap-1" title={serverAutoRun.error}>
            <AlertTriangle className="w-3 h-3 shrink-0" aria-hidden="true" />자동실행 중단 — {serverAutoRun.failed_task_id != null ? taskName(serverAutoRun.failed_task_id) : '실행'} 실패: {serverAutoRun.error}
          </span>
        )}
      </div>

      {/* 본문 */}
      <div className="space-y-6">
        <Task0Section
          projectId={projectId}
          files={files}
          hasPeerIp={hasPeerIp}
          autoRunCurrentTaskId={shownCurrentTaskId}
          onRefresh={refresh}
          onBeforeExtract={async () => {
            const cur = await getAnalysisProject(projectId).catch(() => null)
            if (!cur) return true
            return checkSync(cur)
          }}
        />

        {phases.map((p) => (
          <PhaseSection key={p.phase} title={p.title} total={p.tasks.length} done={p.done}>
            {p.tasks.map((t) => (
              <TaskCard
                key={t.id} task={t} phase={p.phase} isNext={t.id === nextTaskId}
                projectId={projectId} files={files}
                autoRunCurrentTaskId={shownCurrentTaskId}
                timing={shownTimings[t.id]}
                onRefresh={refresh}
                onOutputReplaced={handleOutputReplaced}
                onWillRerun={handleWillRerun}
                onOutputSaved={applyTaskOutputs}
              />
            ))}
          </PhaseSection>
        ))}
      </div>

      {/* 동기화 확인 */}
      <Dialog open={!!syncConfirm} onOpenChange={(open) => { if (!open) syncConfirm?.onCancel() }}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>정책을 먼저 동기화할까요?</DialogTitle>
            <DialogDescription className="text-13">
              기준일 <span className="font-semibold text-status-warn">{syncConfirm?.refDate}</span>과 마지막 동기화 날짜
              ({syncConfirm?.lastSyncDate ?? '없음'})가 다릅니다. 동기화하면 기준일의 정책으로 추출합니다.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter className="gap-2 sm:gap-0">
            <Button variant="ghost" onClick={() => syncConfirm?.onCancel()}>취소</Button>
            <Button variant="subtle" onClick={() => syncConfirm?.onSkip()}>그냥 진행</Button>
            <Button onClick={() => syncConfirm?.onSyncAndProceed()} disabled={syncing}>
              {syncing && <Loader2 className="animate-spin" />} 동기화 후 진행
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

/** Phase 묶음 — 모든 단계가 끝나면 한 줄로 접고, 펼치기로 다시 볼 수 있다. */
function PhaseSection({ title, total, done, children }: {
  title: string; total: number; done: number; children: React.ReactNode
}) {
  const [expanded, setExpanded] = useState(false)
  const allDone = done === total
  const collapsed = allDone && !expanded
  return (
    <section>
      <div className="flex items-center gap-2 mb-3">
        <h2 className="text-xs font-semibold text-ds-on-surface-variant">{title}</h2>
        <span className={`text-11 tabular-nums ${allDone ? 'text-status-ok' : 'text-ds-on-surface-muted'}`}>
          {allDone ? `모두 완료 · ${total}단계` : `${done} / ${total}`}
        </span>
        {allDone && (
          <Button variant="ghost" size="sm" className="ml-auto" onClick={() => setExpanded((v) => !v)} aria-expanded={!collapsed}>
            {collapsed ? <><ChevronDown /> 펼치기</> : <><ChevronUp /> 접기</>}
          </Button>
        )}
      </div>
      <div className={collapsed ? 'hidden' : 'space-y-3'}>{children}</div>
    </section>
  )
}
