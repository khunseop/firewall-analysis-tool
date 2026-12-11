import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Play, Download, CheckCircle2, Loader2, RefreshCw, Info, Lock, SkipForward } from 'lucide-react'
import { runProjectTask, uploadExternalFile, downloadTaskFile } from '@/api/deletionWorkflow'
import { getProjectPipelineTaskResult, waitForPipelineTask, type ProjectFileState } from '@/api/analysisProjects'
import { triggerDownload, getOutputFiles, getExternalFile, formatElapsed, getDownstreamTaskIds, missingRequirements, isSkipped, ALL_TASK_META, type TaskMeta } from './taskMeta'
import { ExternalFileUpload } from './ExternalFileUpload'
import { useConfirm } from '@/components/shared/ConfirmDialog'

function downstreamWarning(taskId: number): string | null {
  const downstreamIds = getDownstreamTaskIds(taskId)
  if (downstreamIds.length === 0) return null
  const names = downstreamIds.map((id) => ALL_TASK_META.find((t) => t.id === id)?.name ?? `Task ${id}`)
  return `이후 단계(${names.join(', ')})의 저장된 출력 파일 ${downstreamIds.length}개가 삭제되고 다시 실행해야 합니다.`
}

export function TaskCard({
  task, projectId, files, phase, autoRunCurrentTaskId, isNext = false,
  timing, onRefresh, onOutputReplaced, onWillRerun, onOutputSaved,
}: {
  task: TaskMeta; projectId: number; files: ProjectFileState[]
  phase: 1 | 2 | 3; autoRunCurrentTaskId: number | null
  /** 아직 끝나지 않은 첫 단계 — 지금 할 일로 강조한다 */
  isNext?: boolean
  timing?: { startedAt: number; completedAt?: number }
  onRefresh: () => void; onOutputReplaced: (taskId: number) => void
  onWillRerun?: (taskId: number) => Promise<void>
  onOutputSaved?: (result: { task_id: number; outputs: { slot: string; filename: string }[] }) => void
}) {
  const [running, setRunning] = useState(false)
  const [replacingSlot, setReplacingSlot] = useState<string | null>(null)
  const replaceRefs = useRef<Record<string, HTMLInputElement | null>>({})
  const [manualStartedAt, setManualStartedAt] = useState<number | null>(null)
  const [manualCompletedMs, setManualCompletedMs] = useState<number | null>(null)
  const [elapsedMs, setElapsedMs] = useState(0)
  const { confirm, ConfirmDialogElement } = useConfirm()

  const outputs = getOutputFiles(files, task.id)
  const done = outputs.length > 0
  const isAutoRunning = autoRunCurrentTaskId === task.id
  // 완료된 태스크는 auto-run이 가리켜도 스피너 대신 체크마크 표시
  const isBlinking = !done && (isAutoRunning || running)
  const missingReqs = done ? [] : missingRequirements(task, files)
  const missing = missingReqs.map((r) => r.label)
  // 이 단계 자신의 업로드 칸은 아래 업로드 줄이 이미 보여 주므로, 앞 단계 결과만 "먼저 필요"로 적는다
  const missingPrior = missingReqs.filter((r) => !r.options.every((o) => o.taskId === task.id)).map((r) => r.label)
  const skipped = isSkipped(task, files)

  // effectiveStartedAt: auto-run은 timing prop, 수동 실행은 로컬 state
  const effectiveStartedAt = isAutoRunning ? (timing?.startedAt ?? null) : manualStartedAt

  // 실행 중 경과 시간 타이머
  useEffect(() => {
    if (!isBlinking || effectiveStartedAt === null) return
    setElapsedMs(Date.now() - effectiveStartedAt)
    const timer = setInterval(() => setElapsedMs(Date.now() - effectiveStartedAt), 100)
    return () => clearInterval(timer)
  }, [isBlinking, effectiveStartedAt])

  // 완료 시간 (ms): auto-run은 timing prop, 수동은 로컬 state
  const displayCompletedMs = done
    ? (timing?.completedAt != null
        ? timing.completedAt - timing.startedAt
        : manualCompletedMs)
    : null

  const handleRun = async () => {
    const isRerun = done
    if (isRerun) {
      const warning = downstreamWarning(task.id)
      if (warning) {
        const ok = await confirm({
          title: `${task.name} 재실행`,
          description: warning,
          confirmLabel: '재실행',
          variant: 'destructive',
        })
        if (!ok) return
      }
    }
    const startMs = Date.now()
    setManualStartedAt(startMs)
    setManualCompletedMs(null)
    setElapsedMs(0)
    setRunning(true)
    try {
      // 재실행 시 이후 태스크 즉시 초기화 (실행 전 UI 즉각 반영)
      if (isRerun && onWillRerun) {
        await onWillRerun(task.id)
      }
      const runResp = await runProjectTask(projectId, task.id)
      const polled = await waitForPipelineTask(runResp.analysis_task_id)
      if (polled.task_status === 'failure') {
        throw new Error(polled.error_message || `${task.name} 실행 실패`)
      }
      const res = await getProjectPipelineTaskResult(projectId, runResp.analysis_task_id)
      setManualCompletedMs(Date.now() - startMs)
      toast.success(`${task.name} 완료 (출력 ${res.outputs.length}개)`)
      // refetch를 기다리지 않고 즉시 캐시에 반영 — 진행률 바가 바로 갱신되도록
      onOutputSaved?.(res)
      if (isRerun) {
        // 재실행 완료: 이후 태스크 자동실행 시작
        onOutputReplaced(task.id)
      } else {
        onRefresh()
      }
    } catch (e: unknown) {
      toast.error((e as Error).message)
      setManualStartedAt(null)
      setManualCompletedMs(null)
    } finally {
      setRunning(false)
    }
  }

  const handleDownload = async (slot: string, filename: string) => {
    try {
      const { blob } = await downloadTaskFile(projectId, task.id, slot)
      triggerDownload(blob, filename)
    } catch (e: unknown) {
      toast.error((e as Error).message)
    }
  }

  const handleReplaceOutput = async (slot: string, file: File) => {
    const warning = downstreamWarning(task.id)
    if (warning) {
      const ok = await confirm({
        title: `${task.name} 출력 파일 교체`,
        description: warning,
        confirmLabel: '교체',
        variant: 'destructive',
      })
      if (!ok) return
    }
    setReplacingSlot(slot)
    try {
      await uploadExternalFile(projectId, task.id, slot, file)
      toast.success(`출력 파일 교체 완료 — 이후 태스크 결과를 재실행해야 합니다.`)
      onOutputReplaced(task.id)
    } catch (e: unknown) {
      toast.error((e as Error).message)
    } finally {
      setReplacingSlot(null)
    }
  }

  const stepLabel = `P${phase}-${task.step}`

  return (
    <>
    {ConfirmDialogElement}
    <div className={`rounded-xl border transition-all ${done ? 'px-4 py-2.5 space-y-2' : 'p-4 space-y-3'} ${
      isBlinking ? 'border-ds-tertiary/50 bg-ds-tertiary/4 shadow-sm' :
      done ? 'border-status-ok-line bg-status-ok-bg/30' :
      isNext ? 'border-ds-tertiary/60 bg-white shadow-sm' :
      skipped ? 'border-ds-outline-variant/20 bg-ds-surface-container-low/40' : 'border-ds-outline-variant/30 bg-white'
    }`}>
      <div className="flex items-start justify-between">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            {isBlinking
              ? <Loader2 className="w-4 h-4 text-ds-tertiary animate-spin shrink-0" />
              : done
                ? <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                : skipped
                  ? <SkipForward className="w-4 h-4 text-ds-on-surface-muted shrink-0" aria-hidden="true" />
                  : <div className={`w-4 h-4 rounded-full border-2 shrink-0 ${isNext ? 'border-ds-tertiary' : 'border-ds-outline-variant/40'}`} />
            }
            <span className={`text-sm font-medium ${skipped ? 'text-ds-on-surface-variant' : 'text-ds-on-surface'}`}>{task.name}</span>
            <span className="px-1.5 py-0.5 text-10 rounded bg-ds-surface-container text-ds-on-surface-variant font-mono shrink-0">
              {stepLabel}
            </span>
            {isNext && !isBlinking && (
              <span className="px-1.5 py-0.5 text-10 rounded bg-ds-tertiary/10 text-ds-tertiary font-semibold shrink-0">다음 단계</span>
            )}
            {skipped && (
              <span className="px-1.5 py-0.5 text-10 rounded bg-ds-surface-container text-ds-on-surface-variant shrink-0">건너뜀 — MIS CSV 없음</span>
            )}
            {task.autoFromDb && (
              <span className="px-1.5 py-0.5 text-10 rounded bg-blue-50 text-blue-600 font-medium shrink-0">
                FAT DB 자동
              </span>
            )}
            {/* 소요 시간 표시 */}
            {isBlinking && effectiveStartedAt !== null && (
              <span className="text-10 text-ds-tertiary/80 font-mono shrink-0">
                {formatElapsed(elapsedMs)}
              </span>
            )}
            {!isBlinking && displayCompletedMs != null && (
              <span className="text-10 text-status-ok font-mono shrink-0">
                완료 · {formatElapsed(displayCompletedMs)}
              </span>
            )}
          </div>
          {/* 끝난 단계는 설명을 접어 남은 단계가 눈에 띄게 한다 */}
          {!done && !skipped && <p className="text-xs text-ds-on-surface-variant mt-0.5 ml-6">{task.description}</p>}
          {!done && !skipped && missingPrior.length > 0 && (
            <p className="flex items-center gap-1 text-11 text-ds-on-surface-muted mt-1 ml-6">
              <Lock className="w-3 h-3 shrink-0" aria-hidden="true" />
              먼저 필요: {missingPrior.join(', ')}
            </p>
          )}
          {/* GSAMS 파일은 사람이 외부에서 받아 와야 하는 유일한 필수 단계 */}
          {task.id === 7 && !getExternalFile(files, 7, 'external_1') && (
            <p className="text-11 text-status-warn bg-status-warn-bg rounded px-2 py-1 mt-1 ml-6">
              Phase 1의 신청번호 추출이 끝나면 그 목록으로 GSAMS에서 신청 정보 Excel을 받아 여기에 올리세요. 올린 뒤 자동실행을 누르면 여기서부터 이어집니다.
            </p>
          )}
        </div>
        <button
          onClick={handleRun}
          disabled={running || isAutoRunning || missing.length > 0}
          title={missing.length > 0 ? `먼저 필요: ${missing.join(', ')}` : undefined}
          className={`flex items-center gap-1 ml-3 px-3 py-1 text-xs rounded-lg disabled:opacity-50 disabled:cursor-not-allowed shrink-0 ${
            isNext && missing.length === 0 ? 'bg-ds-tertiary text-white hover:bg-ds-tertiary/90' : 'bg-ds-tertiary/10 text-ds-tertiary hover:bg-ds-tertiary/20'
          }`}
        >
          {running || isAutoRunning ? <Loader2 className="w-3 h-3 animate-spin" /> : <Play className="w-3 h-3" />}
          {running || isAutoRunning ? '실행 중...' : done ? '재실행' : '실행'}
        </button>
      </div>

      {task.externalInputs && task.externalInputs.length > 0 && (
        <div className="ml-6 space-y-1.5">
          {task.externalInputs.map((inp) => (
            <div key={inp.slot}>
              <ExternalFileUpload
                projectId={projectId} taskId={task.id}
                slot={inp.slot} label={inp.label} required={inp.required} hint={inp.hint}
                existingFile={getExternalFile(files, task.id, inp.slot)}
                onUploaded={onRefresh}
              />
              {!inp.required && inp.slot === 'external_1' && !getExternalFile(files, task.id, inp.slot) && task.id === 12 && (
                <p className="flex items-start gap-1 text-11 text-ds-on-surface-muted mt-1 ml-1">
                  <Info className="w-3 h-3 mt-0.5 shrink-0" aria-hidden="true" />
                  올리지 않으면 데이터 추출 때 받은 사용이력(HA 병합본이 있으면 그것)을 씁니다. 따로 받은 사용이력 파일이 있을 때만 올리세요.
                </p>
              )}
              {!inp.required && inp.slot === 'external_1' && !getExternalFile(files, task.id, inp.slot) && task.id === 5 && (
                <p className="flex items-start gap-1 text-11 text-ds-on-surface-muted mt-1 ml-1">
                  <Info className="w-3 h-3 mt-0.5 shrink-0" aria-hidden="true" />
                  올리지 않으면 이 단계는 건너뛰고, 다음 단계가 신청정보 파싱 결과를 그대로 씁니다.
                </p>
              )}
            </div>
          ))}
        </div>
      )}

      {/* 실행 중 progress bar */}
      {isBlinking && (
        <div className="ml-6 h-0.5 rounded-full bg-ds-tertiary/15 overflow-hidden">
          <div
            className="h-full w-1/3 rounded-full bg-ds-tertiary/60"
            style={{ animation: 'task-progress-slide 1.4s ease-in-out infinite' }}
          />
        </div>
      )}

      {outputs.length > 0 && (
        <div className="ml-6 flex flex-wrap gap-2">
          {outputs.map((f) => (
            <div key={f.slot} className="flex items-center gap-1">
              <button
                onClick={() => handleDownload(f.slot, f.filename)}
                className="flex items-center gap-1 px-2 py-1 text-xs rounded border border-status-ok-line bg-white text-status-ok hover:bg-status-ok-bg"
              >
                <Download className="w-3 h-3" /> {f.filename}
              </button>
              {/* 출력 파일 교체 버튼 */}
              <button
                onClick={() => replaceRefs.current[f.slot]?.click()}
                disabled={replacingSlot === f.slot}
                title="수정된 파일로 교체"
                className="p-1 rounded border border-ds-outline-variant/30 hover:bg-black/5 disabled:opacity-50 text-ds-on-surface-variant hover:text-ds-on-surface"
              >
                {replacingSlot === f.slot
                  ? <Loader2 className="w-3 h-3 animate-spin" />
                  : <RefreshCw className="w-3 h-3" />
                }
              </button>
              <input
                ref={(el) => { replaceRefs.current[f.slot] = el }}
                type="file"
                className="hidden"
                onChange={(e) => e.target.files?.[0] && handleReplaceOutput(f.slot, e.target.files[0])}
              />
            </div>
          ))}
        </div>
      )}
    </div>
    </>
  )
}

// ── 컴포넌트: Task 0 섹션 ────────────────────────────────────────────────────
