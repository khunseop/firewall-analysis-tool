import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertCircle, ChevronDown, ChevronUp, Layers, Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/shared/PageHeader'
import { notify } from '@/lib/notify'
import { cn, formatDate } from '@/lib/utils'
import { queryKeys } from '@/api/queryKeys'
import { getAnalysisProject } from '@/api/analysisProjects'
import { getAnalysisTaskDetail } from '@/api/analysis'
import {
  getWidePolicyProject, getWidePolicyResult, runWidePolicy, searchWidePolicyPolicies, setWidePolicyExisting,
  setWidePolicyOptions, setWidePolicyTarget, uploadWidePolicyCsv, DEFAULT_LIMITS,
  type ColumnMapping, type Limits, type WidePolicyPolicy, type WidePolicyProject,
} from '@/api/widePolicy'
import { TargetStep } from './wide-policy/TargetStep'
import { CsvStep } from './wide-policy/CsvStep'
import { ExistingStep } from './wide-policy/ExistingStep'
import { GroupReview, type LimitsDraft } from './wide-policy/GroupReview'
import { ResultStep } from './wide-policy/ResultStep'
import { ServiceGroupsDialog } from './wide-policy/ServiceGroupsDialog'
import { AnalysisStatus } from './analysis/StatusBadge'
import { statusMetaOf } from './analysis/analysisModel'

const RUNNING = new Set(['pending', 'in_progress'])

const EMPTY_MAPPING: ColumnMapping = {
  src_ip: null, dst_ip: null, protocol: null, dst_port: null,
  src_zone: null, dst_zone: null, application: null, time: null,
}
const MAPPING_KEYS = Object.keys(EMPTY_MAPPING) as (keyof ColumnMapping)[]
const REQUIRED_KEYS: (keyof ColumnMapping)[] = ['src_ip', 'dst_ip', 'protocol', 'dst_port', 'application']

/** 한도 입력값은 문자열로 들고, 서버와 같은 범위를 클라이언트에서도 확인한다 */
const toDraft = (l: Partial<Limits> | undefined): LimitsDraft => {
  const v = { ...DEFAULT_LIMITS, ...l }
  return { max_objects: String(v.max_objects), max_split: String(v.max_split), auto_widen: v.auto_widen, max_services: String(v.max_services), class_c: v.class_c }
}

const parseIntIn = (s: string, lo: number, hi: number): number | null => {
  const t = s.trim()
  if (!/^\d+$/.test(t)) return null
  const n = Number(t)
  return n >= lo && n <= hi ? n : null
}

const normalizeMapping = (m: ColumnMapping | undefined) =>
  Object.fromEntries(MAPPING_KEYS.map((k) => [k, m?.[k] || null]))

/**
 * 단계 카드. summary를 주면 접을 수 있다 — 결과가 나온 뒤 설정 단계(①②)는 한 줄 요약으로 접어 결과가 바로 보이게 한다.
 * 접어도 내용은 그대로 두어(숨김) 입력 중이던 값이 사라지지 않는다.
 */
function StepCard({ no, title, open, done, summary, expanded, onToggle, children }: {
  no: string; title: string; open: boolean; done?: boolean
  summary?: React.ReactNode; expanded?: boolean; onToggle?: () => void
  children: React.ReactNode
}) {
  const collapsible = open && summary !== undefined && !!onToggle
  const collapsed = collapsible && !expanded
  return (
    <section
      className={cn(
        'rounded-xl border p-4',
        open ? 'border-ds-outline-variant/30 bg-white' : 'border-ds-outline-variant/20 bg-ds-surface-container-low/40',
      )}
    >
      <div className={cn('flex items-center gap-3', !collapsed && 'mb-3')}>
        <h2 className={cn('flex items-center gap-2 text-13 font-semibold shrink-0', open ? 'text-ds-on-surface' : 'text-ds-on-surface-muted')}>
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
        {collapsed && <p className="min-w-0 flex-1 truncate text-13 text-ds-on-surface-variant">{summary}</p>}
        {collapsible && (
          <Button variant="ghost" size="sm" onClick={onToggle} aria-expanded={!collapsed} className="ml-auto">
            {collapsed ? <><ChevronDown />변경</> : <><ChevronUp />접기</>}
          </Button>
        )}
      </div>
      {!open ? <p className="text-xs text-ds-on-surface-muted">앞 단계를 먼저 끝내 주세요.</p>
        : <div className={collapsed ? 'hidden' : undefined}>{children}</div>}
    </section>
  )
}

function Body({ projectId, wp }: { projectId: number; wp: WidePolicyProject }) {
  const qc = useQueryClient()
  const config = wp.config

  const [selected, setSelected] = useState<WidePolicyPolicy | null>(null)
  const [savingTarget, setSavingTarget] = useState(false)
  const [savingExisting, setSavingExisting] = useState(false)

  const hideZones = (wp.vendor ?? '').toLowerCase() === 'ngf'
  // 저장된 매핑이 없으면 CSV 머리줄로 추정한 값으로 채운다
  const [mapping, setMapping] = useState<ColumnMapping>(() => ({
    ...EMPTY_MAPPING,
    ...(config.mapping ?? (wp.guess && { ...wp.guess, ...(hideZones ? { src_zone: null, dst_zone: null } : {}) })),
  }))
  const [logPeriod, setLogPeriod] = useState(config.log_period ?? '')
  const [limits, setLimits] = useState<LimitsDraft>(() => toDraft(config.limits))
  const [uploading, setUploading] = useState(false)
  const [starting, setStarting] = useState(false)
  // 열 때 실행 중이던 태스크도 붙잡아 둔다 — 프로젝트를 다시 읽어 running_task_id가 비어도 실패 사유가 남도록
  const [taskId, setTaskId] = useState<number | null>(() => wp.running_task_id ?? null)
  // 결과가 있으면 설정 단계는 접힌 채로 연다
  const [targetExpanded, setTargetExpanded] = useState(() => !wp.has_result)
  const [csvExpanded, setCsvExpanded] = useState(() => !wp.has_result)

  // 대상 정책의 표시 정보(순번·출발지 등) — 읽기 전용 검색으로 찾는다
  const scope = wp.target
  const { data: found } = useQuery({
    queryKey: queryKeys.widePolicyPolicies(projectId, scope?.rule_name ?? ''),
    queryFn: () => searchWidePolicyPolicies(projectId, scope?.rule_name ?? ''),
    enabled: !!scope && selected?.id !== config.policy_id,
    select: (list) => list.find((p) => p.id === config.policy_id) ?? null,
  })
  const selectedPolicy = selected?.id === config.policy_id ? selected : (found ?? null)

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
        qc.removeQueries({ queryKey: queryKeys.widePolicyResult(projectId) })
      }
      setSelected(p)
      qc.setQueryData<WidePolicyProject>(queryKeys.widePolicyProject(projectId), (old) => old && {
        ...old,
        config: { ...old.config, policy_id: p.id },
        policy_missing: false,
        target: sc,
      })
      refreshProject()
    } catch (e) {
      notify('대상 정책 저장 실패', (e as Error).message, 'error')
    } finally {
      setSavingTarget(false)
    }
  }

  const saveExisting = async (ids: number[]) => {
    setSavingExisting(true)
    try {
      const list = await setWidePolicyExisting(projectId, ids)
      qc.removeQueries({ queryKey: queryKeys.widePolicyResult(projectId) })  // 목록이 바뀌면 서버가 결과를 지운다
      qc.setQueryData<WidePolicyProject>(queryKeys.widePolicyProject(projectId), (old) => old && {
        ...old,
        config: { ...old.config, existing_policy_ids: list.map((p) => p.id) },
        existing: list,
        existing_missing: false,
      })
      refreshProject()
    } catch (e) {
      notify('기존 분석정책 저장 실패', (e as Error).message, 'error')
    } finally {
      setSavingExisting(false)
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
  const maxObjects = parseIntIn(limits.max_objects, 2, 100000)
  const maxSplit = parseIntIn(limits.max_split, 1, 20)
  const maxServices = parseIntIn(limits.max_services, 1, 1000)
  const blockReason = (() => {
    if (REQUIRED_KEYS.some((k) => !sendMapping[k])) return '필수 열을 모두 지정해 주세요.'
    if (!!sendMapping.src_zone !== !!sendMapping.dst_zone) return '출발지존과 목적지존 열은 함께 지정해 주세요.'
    return null
  })()
  // 한도 입력 오류는 ③ 다시 계산만 막는다. ② 분석 실행은 저장된 한도를 쓴다.
  const limitsBlockReason =
    maxObjects === null ? '정책당 객체 한도는 2~100000 사이 정수여야 합니다.'
    : maxSplit === null ? '최대 분할은 1~20 사이 정수여야 합니다.'
    : maxServices === null ? '정책당 서비스 한도는 1~1000 사이 정수여야 합니다.'
    : null
  const recalcBlockReason = blockReason ?? limitsBlockReason

  const dirty = wp.has_result && (
    JSON.stringify(normalizeMapping(sendMapping)) !== JSON.stringify(normalizeMapping(config.mapping))
    || logPeriod.trim() !== (config.log_period ?? '')
    || JSON.stringify(limits) !== JSON.stringify(toDraft(config.limits))
  )

  const run = async () => {
    setStarting(true)
    try {
      if (limitsBlockReason) setLimits(toDraft(config.limits))
      await setWidePolicyOptions(projectId, {
        mapping: sendMapping,
        log_period: logPeriod.trim(),
        limits: limitsBlockReason
          ? { ...DEFAULT_LIMITS, ...config.limits }
          : { max_objects: maxObjects as number, max_split: maxSplit as number, auto_widen: limits.auto_widen, max_services: maxServices as number, class_c: limits.class_c },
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
  const existingCount = wp.existing?.length ?? 0
  const targetSummary = scope
    ? <><span className="font-semibold text-ds-on-surface">{scope.rule_name}</span>{existingCount > 0 ? ` · 기존 분석정책 ${existingCount}개 기준 증분 분석` : ' · 일반 분석'}</>
    : null
  const csvSummary = wp.csv
    ? <><span className="font-semibold text-ds-on-surface">{wp.csv.filename}</span>{config.log_period ? ` · 기간 ${config.log_period}` : ''}</>
    : null

  return (
    <div className="flex flex-col gap-4">
      <StepCard
        no="1" title="대상 정책" open done={targetDone}
        summary={wp.has_result && targetDone && !wp.existing_missing ? targetSummary : undefined}
        expanded={targetExpanded} onToggle={() => setTargetExpanded((v) => !v)}
      >
        <TargetStep
          projectId={projectId}
          selected={selectedPolicy}
          scope={scope}
          policyMissing={wp.policy_missing}
          saving={savingTarget}
          disabled={running}
          onSelect={selectTarget}
        />
        {targetDone && (
          <div className="mt-4 border-t border-ds-outline-variant/20 pt-3">
            <h3 className="mb-1.5 text-xs font-semibold text-ds-on-surface">기존 분석정책 (증분 분석, 선택)</h3>
            <ExistingStep
              projectId={projectId}
              targetId={config.policy_id}
              targetName={scope?.rule_name}
              targetRuleId={scope?.rule_id ?? undefined}
              existing={wp.existing ?? []}
              missing={wp.existing_missing}
              saving={savingExisting}
              disabled={running}
              onChange={saveExisting}
            />
          </div>
        )}
      </StepCard>

      <StepCard
        no="2" title="로그 CSV" open={targetDone} done={csvDone && wp.has_result}
        // 실패하면 사유가 이 카드 안에 나오므로 접지 않는다
        summary={wp.has_result && csvDone && !(failure && !running) ? csvSummary : undefined}
        expanded={csvExpanded} onToggle={() => setCsvExpanded((v) => !v)}
      >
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
                baseSeq={selectedPolicy && selectedPolicy.rule_name === result.scope.rule_name ? selectedPolicy.seq : null}
                limits={limits}
                onLimitsChange={setLimits}
                dirty={dirty}
                recalcBlockReason={recalcBlockReason}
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
        description={project && (
          <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5 tabular-nums">
            <AnalysisStatus meta={statusMetaOf(project.status, 'project', project.has_running_task)} />
            <span>광대역 정책 대체</span>
            <span className="font-mono">{project.device_name} ({project.device_ip})</span>
            {project.last_worked_at && (
              <span>마지막 작업 {formatDate(project.last_worked_at)}{project.last_worker ? ` · ${project.last_worker}` : ''}</span>
            )}
            {project.memo && <span>{project.memo}</span>}
          </span>
        )}
        back={{ to: '/analysis', label: '분석' }}
        actions={
          <Button variant="subtle" onClick={() => setGroupsOpen(true)}>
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
