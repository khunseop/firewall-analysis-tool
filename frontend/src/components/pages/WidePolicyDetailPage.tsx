import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, Layers, Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/shared/PageHeader'
import { notify } from '@/lib/notify'
import { cn } from '@/lib/utils'
import { queryKeys } from '@/api/queryKeys'
import { getAnalysisProject } from '@/api/analysisProjects'
import { getAnalysisTaskDetail } from '@/api/analysis'
import {
  getWidePolicyProject, getWidePolicyResult, runWidePolicy, searchWidePolicyPolicies, setWidePolicyOptions,
  setWidePolicyTarget, uploadWidePolicyCsv,
  type ColumnMapping, type GroupOption, type TargetScope, type WidePolicyPolicy, type WidePolicyProject,
} from '@/api/widePolicy'
import { TargetStep } from './wide-policy/TargetStep'
import { CsvStep } from './wide-policy/CsvStep'
import { GroupReview } from './wide-policy/GroupReview'
import { ResultStep } from './wide-policy/ResultStep'
import { ServiceGroupsDialog } from './wide-policy/ServiceGroupsDialog'

const MODULE_PATH = '/analysis/projects/wide_policy_replacement'
const RUNNING = new Set(['pending', 'in_progress'])

const EMPTY_MAPPING: ColumnMapping = {
  src_ip: null, dst_ip: null, protocol: null, dst_port: null,
  src_zone: null, dst_zone: null, application: null, time: null,
}
const MAPPING_KEYS = Object.keys(EMPTY_MAPPING) as (keyof ColumnMapping)[]
const REQUIRED_KEYS: (keyof ColumnMapping)[] = ['src_ip', 'dst_ip', 'protocol', 'dst_port']

/** 기본값(넓히지 않음·목표 없음)인 항목은 빼서, 저장본과 화면 값을 비교할 수 있게 한다 */
const normalizeOptions = (o: Record<string, GroupOption> | undefined) =>
  Object.fromEntries(
    Object.entries(o ?? {})
      .filter(([, v]) => v.widen || v.target != null)
      .sort(([a], [b]) => a.localeCompare(b)),
  )

const normalizeMapping = (m: ColumnMapping | undefined) =>
  Object.fromEntries(MAPPING_KEYS.map((k) => [k, m?.[k] || null]))

function StepCard({ no, title, open, done, children }: {
  no: string; title: string; open: boolean; done?: boolean; children: React.ReactNode
}) {
  return (
    <section
      className={cn(
        'rounded-xl border p-4',
        open ? 'border-ds-outline-variant/30 bg-white' : 'border-ds-outline-variant/20 bg-ds-surface-container-low/40',
      )}
    >
      <h2 className={cn('mb-3 flex items-center gap-2 text-13 font-semibold', open ? 'text-ds-on-surface' : 'text-ds-on-surface-muted')}>
        <span
          className={cn(
            'flex h-6 w-6 items-center justify-center rounded-full text-xs',
            done ? 'bg-status-ok-bg text-status-ok' : open ? 'bg-ds-tertiary/10 text-ds-tertiary' : 'bg-ds-surface-container text-ds-on-surface-muted',
          )}
        >
          {no}
        </span>
        {title}
      </h2>
      {open ? children : <p className="text-xs text-ds-on-surface-muted">앞 단계를 먼저 끝내 주세요.</p>}
    </section>
  )
}

function Body({ projectId, wp }: { projectId: number; wp: WidePolicyProject }) {
  const qc = useQueryClient()
  const config = wp.config

  const [selected, setSelected] = useState<WidePolicyPolicy | null>(null)
  const [scope, setScope] = useState<TargetScope | null>(null)
  const [savingTarget, setSavingTarget] = useState(false)
  const [restoring, setRestoring] = useState(!!config.policy_id && !wp.policy_missing)

  const [mapping, setMapping] = useState<ColumnMapping>(() => ({ ...EMPTY_MAPPING, ...config.mapping }))
  const [logPeriod, setLogPeriod] = useState(config.log_period ?? '')
  const [groupOptions, setGroupOptions] = useState<Record<string, GroupOption>>(() => config.group_options ?? {})
  const [uploading, setUploading] = useState(false)
  const [starting, setStarting] = useState(false)
  const [taskId, setTaskId] = useState<number | null>(null)

  const hideZones = (wp.vendor ?? '').toLowerCase() === 'ngf'

  // 새로고침 뒤: 저장된 대상 정책의 범위 경고와 표시 정보를 다시 읽는다(같은 정책 재저장은 옵션·결과를 지우지 않는다)
  useEffect(() => {
    if (!config.policy_id || wp.policy_missing || !restoring) return
    let cancelled = false
    const policyId = config.policy_id
    setWidePolicyTarget(projectId, policyId)
      .then(async (sc) => {
        if (cancelled) return
        setScope(sc)
        const found = (await searchWidePolicyPolicies(projectId, sc.rule_name)).find((p) => p.id === policyId)
        if (!cancelled && found) setSelected(found)
      })
      .catch((e: Error) => { if (!cancelled) notify('대상 정책 불러오기 실패', e.message, 'error') })
      .finally(() => { if (!cancelled) setRestoring(false) })
    return () => { cancelled = true }
  }, [projectId, config.policy_id, wp.policy_missing, restoring])

  const activeTaskId = taskId ?? wp.running_task_id
  const { data: task } = useQuery({
    queryKey: queryKeys.analysisTask(activeTaskId ?? undefined),
    queryFn: () => getAnalysisTaskDetail(activeTaskId as number),
    enabled: activeTaskId !== null,
    refetchInterval: (q) => (!q.state.data || RUNNING.has(q.state.data.task_status) ? 2_000 : false),
  })
  const running = activeTaskId !== null && (!task || RUNNING.has(task.task_status))
  const taskStatus = task?.task_status

  // 실행이 끝나면 상태·결과를 다시 읽는다
  useEffect(() => {
    if (taskStatus === 'success' || taskStatus === 'failure') {
      qc.invalidateQueries({ queryKey: queryKeys.widePolicyProject(projectId) })
      qc.invalidateQueries({ queryKey: queryKeys.widePolicyResult(projectId) })
      qc.invalidateQueries({ queryKey: queryKeys.analysisProject(projectId) })
    }
  }, [taskStatus, activeTaskId, projectId, qc])

  const targetDone = !!config.policy_id && !wp.policy_missing
  const csvDone = targetDone && !!wp.csv
  const showResult = csvDone && wp.has_result && !running

  const { data: result } = useQuery({
    queryKey: queryKeys.widePolicyResult(projectId),
    queryFn: () => getWidePolicyResult(projectId),
    enabled: showResult,
  })

  const refreshProject = () => {
    qc.invalidateQueries({ queryKey: queryKeys.widePolicyProject(projectId) })
    qc.invalidateQueries({ queryKey: queryKeys.analysisProject(projectId) })
  }

  const selectTarget = async (p: WidePolicyPolicy) => {
    setSavingTarget(true)
    try {
      const sc = await setWidePolicyTarget(projectId, p.id)
      if (p.id !== config.policy_id) {
        setGroupOptions({})  // 서버가 정책이 바뀌면 묶음 옵션과 결과를 지운다
        qc.removeQueries({ queryKey: queryKeys.widePolicyResult(projectId) })
      }
      setSelected(p)
      setScope(sc)
      setRestoring(false)
      refreshProject()
    } catch (e) {
      notify('대상 정책 저장 실패', (e as Error).message, 'error')
    } finally {
      setSavingTarget(false)
    }
  }

  const upload = async (file: File) => {
    setUploading(true)
    try {
      const res = await uploadWidePolicyCsv(projectId, file)
      setMapping({ ...EMPTY_MAPPING, ...res.guess, ...(hideZones ? { src_zone: null, dst_zone: null } : {}) })
      qc.removeQueries({ queryKey: queryKeys.widePolicyResult(projectId) })
      refreshProject()
    } catch (e) {
      notify('로그 CSV 올리기 실패', (e as Error).message, 'error')
    } finally {
      setUploading(false)
    }
  }

  const header = wp.header ?? []
  const sendMapping: ColumnMapping = hideZones ? { ...mapping, src_zone: null, dst_zone: null } : mapping
  const blockReason = (() => {
    if (REQUIRED_KEYS.some((k) => !sendMapping[k])) return '필수 열을 모두 지정해 주세요.'
    if (!!sendMapping.src_zone !== !!sendMapping.dst_zone) return '출발지존과 목적지존 열은 함께 지정해 주세요.'
    if (scope?.applications != null && !sendMapping.application) return '애플리케이션 열을 지정해 주세요.'
    return null
  })()

  const dirty = wp.has_result && (
    JSON.stringify(normalizeMapping(sendMapping)) !== JSON.stringify(normalizeMapping(config.mapping))
    || logPeriod.trim() !== (config.log_period ?? '')
    || JSON.stringify(normalizeOptions(groupOptions)) !== JSON.stringify(normalizeOptions(config.group_options))
  )

  const run = async () => {
    setStarting(true)
    try {
      await setWidePolicyOptions(projectId, {
        mapping: sendMapping,
        log_period: logPeriod.trim(),
        group_options: normalizeOptions(groupOptions),
      })
      const { analysis_task_id } = await runWidePolicy(projectId)
      setTaskId(analysis_task_id)
      qc.removeQueries({ queryKey: queryKeys.widePolicyResult(projectId) })  // 서버가 이전 결과를 지웠다
      refreshProject()
    } catch (e) {
      notify('분석 실행 실패', (e as Error).message, 'error')
    } finally {
      setStarting(false)
    }
  }

  const failure = task?.task_status === 'failure' ? (task.error_message || '알 수 없는 오류') : null

  return (
    <div className="flex flex-col gap-4">
      <StepCard no="1" title="대상 정책" open done={targetDone}>
        <TargetStep
          projectId={projectId}
          selected={selected}
          scope={scope}
          restoring={restoring}
          policyMissing={wp.policy_missing}
          saving={savingTarget}
          disabled={running}
          onSelect={selectTarget}
        />
      </StepCard>

      <StepCard no="2" title="로그 CSV" open={targetDone} done={csvDone && wp.has_result}>
        <CsvStep
          csv={wp.csv}
          header={header}
          hideZones={hideZones}
          mapping={mapping}
          onMappingChange={(key, value) => setMapping((m) => ({ ...m, [key]: value }))}
          logPeriod={logPeriod}
          onLogPeriodChange={setLogPeriod}
          uploading={uploading}
          onUpload={upload}
          blockReason={blockReason}
          starting={starting}
          running={running}
          onRun={run}
          failure={running ? null : failure}
        />
      </StepCard>

      {running ? (
        <section className="rounded-xl border border-ds-outline-variant/30 bg-white p-4 space-y-2">
          <p className="flex items-center gap-1.5 text-13 font-semibold text-ds-on-surface">
            <Loader2 className="w-4 h-4 animate-spin text-ds-tertiary" aria-hidden="true" />
            {task?.task_status === 'in_progress' ? '분석 중입니다…' : '분석을 기다리는 중입니다…'}
          </p>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-ds-surface-container" role="progressbar" aria-label="분석 진행 중">
            <div className="h-full w-1/3 animate-pulse rounded-full bg-ds-tertiary" />
          </div>
          <p className="text-xs text-ds-on-surface-variant">로그가 크면 몇 분 걸릴 수 있습니다. 이 화면을 떠나도 분석은 계속됩니다.</p>
        </section>
      ) : (
        <>
          <StepCard no="3" title="묶음 검토" open={showResult && !!result}>
            {result && (
              <GroupReview
                result={result}
                baseSeq={selected && selected.rule_name === result.scope.rule_name ? selected.seq : null}
                options={groupOptions}
                onOptionChange={(key, opt) => setGroupOptions((o) => ({ ...o, [key]: opt }))}
                dirty={dirty}
                recalcBlockReason={blockReason}
                starting={starting}
                onRecalc={run}
              />
            )}
          </StepCard>
          <StepCard no="4" title="결과" open={showResult && !!result} done={!!result && result.verify.missing_count === 0 && result.verify.over.length === 0}>
            {result && <ResultStep projectId={projectId} result={result} />}
          </StepCard>
        </>
      )}
    </div>
  )
}

export default function WidePolicyDetailPage() {
  const { id } = useParams<{ id: string }>()
  const projectId = Number(id)
  const [groupsOpen, setGroupsOpen] = useState(false)

  const { data: project } = useQuery({
    queryKey: queryKeys.analysisProject(projectId),
    queryFn: () => getAnalysisProject(projectId),
  })
  const { data: wp, isLoading, error } = useQuery({
    queryKey: queryKeys.widePolicyProject(projectId),
    queryFn: () => getWidePolicyProject(projectId),
  })

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={project?.name ?? '광대역 정책 대체'}
        description={project ? `${project.device_name} (${project.device_ip})` : undefined}
        back={{ to: MODULE_PATH, label: '광대역 정책 대체' }}
        actions={
          <Button variant="outline" onClick={() => setGroupsOpen(true)}>
            <Layers /> 묶음표 편집
          </Button>
        }
      />

      {isLoading ? (
        <p className="flex items-center gap-1.5 text-13 text-ds-on-surface-variant">
          <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> 불러오는 중…
        </p>
      ) : error || !wp ? (
        <p className="flex items-center gap-1.5 text-13 text-ds-error">
          <AlertCircle className="w-4 h-4" aria-hidden="true" /> {(error as Error | null)?.message ?? '프로젝트를 불러오지 못했습니다.'}
        </p>
      ) : (
        <Body key={projectId} projectId={projectId} wp={wp} />
      )}

      <ServiceGroupsDialog open={groupsOpen} onOpenChange={setGroupsOpen} />
    </div>
  )
}
