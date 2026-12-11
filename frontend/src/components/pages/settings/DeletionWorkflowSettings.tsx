import { useCallback, useMemo, useRef, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, Download, FlaskConical, Info, Loader2, Upload, XCircle } from 'lucide-react'
import { useExportAction } from '@/hooks/useExportAction'
import { useConfirm } from '@/components/shared/ConfirmDialog'
import { errorMessage } from '@/lib/errorMessage'
import { ApiError } from '@/api/client'
import {
  getDeletionWorkflowConfig, updateDeletionWorkflowConfig, exportDeletionWorkflowConfig, importDeletionWorkflowConfig,
  restoreDeletionWorkflowConfigVersion, getDeletionWorkflowConfigHistory, testDeletionWorkflowParsing,
  type DwConfig, type DwConfigError, type DwParsingTestResult,
} from '@/api/settings'
import { listDevices } from '@/api/devices'
import { queryKeys } from '@/api/queryKeys'
import { SettingsSaveBar } from './SettingsSaveBar'
import { useReportDirty } from './dirtyContext'
import { ExceptionTable, type ExceptionItem } from './ExceptionTable'
import { DuplicatePolicyTable, type DuplicatePolicyItem } from './DuplicatePolicyTable'
import { TextField, NumberField, ListField, MapField, ColorField } from './dwConfigFields'
import { DwFormContext, getPath, setPath, fieldId } from './dwConfigModel'
import { DwConfigHistory } from './DwConfigHistory'
import { DW_SECTIONS, pathLabel, sectionIdForPath } from './dwConfigLabels'

type SectionId = typeof DW_SECTIONS[number]['id']

function Section({ id, title, description, children }: {
  id: SectionId; title: string; description: React.ReactNode; children: React.ReactNode
}) {
  return (
    <section aria-labelledby={`${id}-title`} className="scroll-mt-4 border-t border-ds-outline-variant/15 pt-6 first:border-t-0 first:pt-0" id={id}>
      <h3 id={`${id}-title`} className="text-sm font-semibold text-ds-on-surface">{title}</h3>
      <p className="mt-1 max-w-3xl text-xs leading-relaxed text-ds-on-surface-variant">{description}</p>
      <div className="mt-4">{children}</div>
    </section>
  )
}

function validationErrors(e: unknown): DwConfigError[] | null {
  if (!(e instanceof ApiError) || e.status !== 422) return null
  const errors = (e.detail as { errors?: unknown } | null)?.errors
  return Array.isArray(errors) ? errors as DwConfigError[] : null
}

const PARSE_FIELDS = ['Request Type', 'Request ID', 'Ruleset ID', 'MIS ID', 'Request User', 'Start Date', 'End Date'] as const

function ParsingTester({ requestParsing }: { requestParsing: Record<string, unknown> }) {
  const [ruleName, setRuleName] = useState('')
  const [description, setDescription] = useState('')
  const [result, setResult] = useState<DwParsingTestResult | null>(null)
  const test = useMutation({
    mutationFn: () => testDeletionWorkflowParsing(requestParsing, ruleName, description),
    onSuccess: setResult,
    onError: (e: unknown) => toast.error(errorMessage(e, '테스트를 실행하지 못했습니다. 잠시 후 다시 시도하세요.')),
  })
  const found = result?.result && result.result['Request ID']

  return (
    <div className="rounded-lg border border-ds-outline-variant/15 bg-ds-surface-container-low/40 p-4">
      <div className="flex items-center gap-2">
        <FlaskConical className="w-4 h-4 text-ds-tertiary" aria-hidden />
        <p className="text-xs font-semibold text-ds-on-surface">패턴 시험해 보기</p>
        <p className="text-11 text-ds-on-surface-variant">저장하지 않은 지금 입력값으로 실제 파서를 돌립니다.</p>
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-[14rem_1fr_auto] md:items-end">
        <div>
          <label htmlFor="dw-test-rulename" className="block text-11 font-semibold text-ds-on-surface-variant">정책명</label>
          <input id="dw-test-rulename" value={ruleName} onChange={(e) => setRuleName(e.target.value)} spellCheck={false}
            className="mt-1 w-full h-8 px-2.5 text-xs font-mono bg-white border border-ds-outline-variant/30 rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary" />
        </div>
        <div>
          <label htmlFor="dw-test-desc" className="block text-11 font-semibold text-ds-on-surface-variant">정책 설명</label>
          <input id="dw-test-desc" value={description} onChange={(e) => setDescription(e.target.value)} spellCheck={false}
            placeholder="장비에서 정책 설명을 그대로 복사해 붙여 넣으세요"
            className="mt-1 w-full h-8 px-2.5 text-xs font-mono bg-white border border-ds-outline-variant/30 rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary" />
        </div>
        <button
          type="button"
          onClick={() => test.mutate()}
          disabled={test.isPending || (!ruleName.trim() && !description.trim())}
          className="flex h-8 items-center justify-center gap-1.5 px-3 text-xs font-semibold text-ds-tertiary bg-white border border-ds-tertiary/30 rounded-lg hover:bg-ds-tertiary/5 disabled:opacity-40 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40"
        >
          {test.isPending && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
          시험
        </button>
      </div>
      {result && (
        <div role="status" className="mt-3">
          {result.errors.length > 0 ? (
            <ul className="space-y-0.5">
              {result.errors.map((e) => (
                <li key={e.path} className="text-11 text-ds-error"><strong className="font-semibold">{pathLabel(e.path)}</strong>: {e.message}</li>
              ))}
            </ul>
          ) : (
            <>
              <p className={`text-11 font-semibold ${found ? 'text-status-ok' : 'text-status-warn'}`}>
                {found ? '신청 정보를 찾았습니다.' : '어떤 패턴과도 맞지 않아 신청 정보가 비어 있습니다.'}
              </p>
              <dl className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4 lg:grid-cols-7">
                {PARSE_FIELDS.map((f) => (
                  <div key={f} className="min-w-0">
                    <dt className="text-11 text-ds-on-surface-variant">{f}</dt>
                    <dd className="truncate text-xs font-mono tabular-nums text-ds-on-surface">{result.result?.[f] ?? '—'}</dd>
                  </div>
                ))}
              </dl>
            </>
          )}
        </div>
      )}
    </div>
  )
}

export function DeletionWorkflowSettings() {
  const queryClient = useQueryClient()
  const { confirm, ConfirmDialogElement } = useConfirm()
  // 서버 값 위에 편집본을 얹는다. 저장·되돌리기·복구 때 formKey를 바꿔 목록·맵 입력의 내부 상태도 새로 맞춘다.
  const [draft, setDraft] = useState<DwConfig | null>(null)
  const [formKey, setFormKey] = useState(0)
  const [serverErrors, setServerErrors] = useState<DwConfigError[]>([])
  const [localErrors, setLocalErrors] = useState<Record<string, string>>({})
  const [restoring, setRestoring] = useState<number | null>(null)
  const [importing, setImporting] = useState(false)
  const importRef = useRef<HTMLInputElement>(null)

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: queryKeys.deletionWorkflowConfig,
    queryFn: getDeletionWorkflowConfig,
  })
  const { data: history = [] } = useQuery({
    queryKey: queryKeys.deletionWorkflowConfigHistory,
    queryFn: getDeletionWorkflowConfigHistory,
  })
  const { data: devices = [] } = useQuery({ queryKey: queryKeys.devices, queryFn: listDevices })

  const serverConfig = useMemo(() => data?.config ?? {}, [data])
  const values = draft ?? serverConfig
  const dirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(serverConfig)
  useReportDirty(dirty)

  const resetForm = useCallback(() => {
    setDraft(null)
    setServerErrors([])
    setLocalErrors({})
    setFormKey((k) => k + 1)
  }, [])

  const errorMap = useMemo(() => Object.fromEntries(serverErrors.map((e) => [e.path, e.message])), [serverErrors])
  const form = useMemo(() => ({
    get: (path: string) => getPath(values, path),
    set: (path: string, value: unknown) => {
      setDraft((prev) => setPath(prev ?? serverConfig, path, value))
      // 고친 항목의 서버 오류는 지운다 — 다음 저장 때 다시 검증된다
      setServerErrors((prev) => prev.some((e) => e.path === path || e.path.startsWith(`${path}.`))
        ? prev.filter((e) => e.path !== path && !e.path.startsWith(`${path}.`))
        : prev)
    },
    errors: errorMap,
    reportLocalError: (path: string, message: string | null) => setLocalErrors((prev) => {
      if (!message) { const rest = { ...prev }; delete rest[path]; return rest }
      return { ...prev, [path]: message }
    }),
  }), [values, serverConfig, errorMap])

  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.deletionWorkflowConfig })

  const saveMutation = useMutation({
    mutationFn: () => updateDeletionWorkflowConfig(values),
    onSuccess: async (v) => {
      await invalidate()
      resetForm()
      toast.success(`설정을 저장했습니다 (v${v.version}).`)
    },
    onError: (e: unknown) => {
      const errors = validationErrors(e)
      if (errors) {
        setServerErrors(errors)
        toast.error(`고쳐야 할 설정이 ${errors.length}건 있습니다. 위쪽 목록에서 확인하세요.`)
        document.getElementById('dw-error-summary')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      } else {
        toast.error(errorMessage(e, '설정을 저장하지 못했습니다. 잠시 후 다시 시도하세요.'))
      }
    },
  })

  const handleRestore = async (version: number) => {
    const ok = await confirm({
      title: `v${version}으로 되돌리기`,
      description: `v${version}의 설정을 새 버전으로 저장합니다. 지금 설정도 이력에 남아 있어 다시 돌아올 수 있습니다.${dirty ? ' 저장하지 않은 편집 내용은 사라집니다.' : ''}`,
      confirmLabel: '되돌리기',
    })
    if (!ok) return
    setRestoring(version)
    try {
      const saved = await restoreDeletionWorkflowConfigVersion(version)
      await invalidate()
      resetForm()
      toast.success(`v${version}으로 되돌렸습니다 (v${saved.version}로 저장).`)
    } catch (e) {
      const errors = validationErrors(e)
      toast.error(errors
        ? `v${version}에 지금 기준으로 잘못된 값이 ${errors.length}건 있어 되돌릴 수 없습니다.`
        : errorMessage(e, '되돌리지 못했습니다. 잠시 후 다시 시도하세요.'))
    } finally {
      setRestoring(null)
    }
  }

  const exportAction = useExportAction()
  const handleExport = async () => {
    try {
      await exportAction.run(async () => {
        const { blob, filename } = await exportDeletionWorkflowConfig()
        const url = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.download = filename
        a.click()
        URL.revokeObjectURL(url)
      })
    } catch (e) {
      toast.error(errorMessage(e, '백업 파일 다운로드에 실패했습니다.'))
    }
  }

  const handleImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const ok = await confirm({
      title: '백업 파일로 복구',
      description: `'${file.name}'의 내용을 새 버전으로 저장합니다. 지금 설정은 변경 이력에 남아 되돌릴 수 있습니다.${dirty ? ' 저장하지 않은 편집 내용은 사라집니다.' : ''}`,
      confirmLabel: '복구',
    })
    if (!ok) {
      if (importRef.current) importRef.current.value = ''
      return
    }
    setImporting(true)
    try {
      await importDeletionWorkflowConfig(file)
      await invalidate()
      resetForm()
      toast.success('백업 파일로 복구했습니다.')
    } catch (err) {
      const errors = validationErrors(err)
      toast.error(errors
        ? `백업 파일에 잘못된 값이 ${errors.length}건 있어 복구하지 않았습니다: ${errors.slice(0, 2).map((x) => `${pathLabel(x.path)} — ${x.message}`).join(' / ')}`
        : errorMessage(err, '복구에 실패했습니다. 백업 파일(JSON)이 맞는지 확인하세요.'))
    } finally {
      setImporting(false)
      if (importRef.current) importRef.current.value = ''
    }
  }

  // ── 예외 표 ──
  const getExceptions = (key: string): ExceptionItem[] => (getPath(values, `exceptions.${key}`) ?? []) as ExceptionItem[]
  const setExceptions = (key: string, items: unknown[]) => form.set(`exceptions.${key}`, items)
  const exceptionProps = (key: string, keyField: 'id' | 'name' | 'pattern') => ({
    items: getExceptions(key),
    keyField,
    onAdd: () => setExceptions(key, [...getExceptions(key), { [keyField]: '', reason: '' }]),
    onRemove: (i: number) => setExceptions(key, getExceptions(key).filter((_, idx) => idx !== i)),
    onUpdate: (i: number, patch: Partial<ExceptionItem>) =>
      setExceptions(key, getExceptions(key).map((item, idx) => idx === i ? { ...item, ...patch } : item)),
    onBulkAdd: (items: ExceptionItem[]) => setExceptions(key, [...getExceptions(key), ...items]),
    fieldError: (i: number, field: string) => errorMap[`exceptions.${key}.${i}.${field}`],
  })
  const duplicates = getExceptions('duplicate_policies') as unknown as DuplicatePolicyItem[]

  const errorCountBySection = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const e of serverErrors) counts[sectionIdForPath(e.path)] = (counts[sectionIdForPath(e.path)] ?? 0) + 1
    for (const p of Object.keys(localErrors)) counts[sectionIdForPath(p)] = (counts[sectionIdForPath(p)] ?? 0) + 1
    return counts
  }, [serverErrors, localErrors])

  const goTo = (path: string) => {
    const el = document.getElementById(fieldId(path)) ?? document.getElementById(sectionIdForPath(path))
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) el.focus({ preventScroll: true })
  }

  if (isLoading) return <div className="py-8 text-center text-sm text-ds-on-surface-variant">로딩 중…</div>
  if (isError || !data) {
    return (
      <div role="alert" className="py-8 text-center text-sm text-ds-error">
        삭제 워크플로우 설정을 불러오지 못했습니다.{' '}
        <button type="button" onClick={() => refetch()} className="font-semibold underline">다시 시도</button>
      </div>
    )
  }

  const latest = history[0]
  const localErrorList = Object.values(localErrors)
  const blockedReason = localErrorList.length > 0 ? localErrorList[0] : null

  return (
    <DwFormContext.Provider value={form}>
      {ConfirmDialogElement}
      <div className="grid gap-8 lg:grid-cols-[10.5rem_minmax(0,1fr)]">
        <nav aria-label="삭제 워크플로우 설정 섹션" className="lg:sticky lg:top-4 lg:self-start">
          <ul className="flex flex-wrap gap-1.5 lg:flex-col lg:gap-0.5">
            {DW_SECTIONS.map((sec) => {
              const count = errorCountBySection[sec.id] ?? 0
              return (
                <li key={sec.id}>
                  <a
                    href={`#${sec.id}`}
                    onClick={(e) => { e.preventDefault(); document.getElementById(sec.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }}
                    className="flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-ds-on-surface-variant border border-ds-outline-variant/30 lg:border-transparent hover:bg-ds-surface-container-low hover:text-ds-on-surface transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40"
                  >
                    {sec.label}
                    {count > 0 && (
                      <span className="rounded-full bg-status-danger-bg px-1.5 text-11 font-semibold tabular-nums text-ds-error" aria-label={`오류 ${count}건`}>{count}</span>
                    )}
                  </a>
                </li>
              )
            })}
          </ul>
        </nav>

        <div key={formKey} className="min-w-0 space-y-6">
          {data.status === 'corrupt' && (
            <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-danger-line bg-status-danger-bg px-5 py-3.5">
              <XCircle className="w-4 h-4 shrink-0 text-ds-error" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="text-13 font-semibold text-ds-error">저장된 설정을 읽을 수 없어 삭제 워크플로우 실행이 멈춰 있습니다.</p>
                <p className="mt-0.5 text-11 text-ds-on-surface-variant">
                  아래 화면은 기본값입니다. 최근 버전으로 되돌리거나, 값을 확인한 뒤 저장하면 다시 실행됩니다. ({data.error})
                </p>
              </div>
              {latest && (
                <button
                  type="button"
                  onClick={() => handleRestore(latest.version)}
                  disabled={restoring !== null}
                  className="shrink-0 px-3 py-1.5 bg-ds-error text-white text-xs font-semibold rounded-lg hover:brightness-110 disabled:opacity-50 transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-error/40 focus-visible:ring-offset-2"
                >
                  v{latest.version}으로 되돌리기
                </button>
              )}
            </div>
          )}
          {data.status === 'missing' && (
            <div className="flex items-start gap-2.5 rounded-xl border border-ds-outline-variant/20 bg-status-info-bg px-5 py-3">
              <Info className="w-4 h-4 mt-px shrink-0 text-status-info" aria-hidden />
              <p className="text-xs text-ds-on-surface">아직 저장된 설정이 없어 기본값을 보여 줍니다. 값을 채운 뒤 저장하면 그때부터 적용되고 이력이 남습니다.</p>
            </div>
          )}
          {serverErrors.length > 0 && (
            <div id="dw-error-summary" role="alert" className="rounded-xl border border-status-danger-line bg-status-danger-bg px-5 py-3.5">
              <p className="text-13 font-semibold text-ds-error">저장하지 않았습니다 — 고쳐야 할 설정 {serverErrors.length}건</p>
              <ul className="mt-2 space-y-1">
                {serverErrors.map((e) => (
                  <li key={e.path} className="text-xs text-ds-on-surface">
                    <button type="button" onClick={() => goTo(e.path)} className="font-semibold text-ds-error underline underline-offset-2 hover:no-underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-error/40 rounded">
                      {pathLabel(e.path)}
                    </button>
                    <span className="text-ds-on-surface-variant"> — {e.message}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {data.warnings.length > 0 && serverErrors.length === 0 && data.status !== 'corrupt' && (
            <div className="rounded-xl border border-status-warn-line bg-status-warn-bg px-5 py-3.5">
              <p className="flex items-center gap-2 text-13 font-semibold text-status-warn">
                <AlertTriangle className="w-4 h-4 shrink-0" aria-hidden />
                저장된 설정에서 확인이 필요한 항목 {data.warnings.length}건
              </p>
              <ul className="mt-1.5 list-disc space-y-0.5 pl-10 text-xs text-ds-on-surface">
                {data.warnings.map((w) => <li key={w}>{w}</li>)}
              </ul>
            </div>
          )}

          <Section id="dw-exceptions" title="예외" description="삭제 대상으로 분류하지 않을 정책입니다. 기간을 적으면 그 기간에만 예외로 봅니다.">
            <div className="space-y-6">
              <ExceptionTable title="신청번호 예외" keyPlaceholder="신청번호 (예: REQ-1234)" category="request_ids" {...exceptionProps('request_ids', 'id')} />
              <ExceptionTable
                title="정책명 패턴 예외"
                description="정책명이 이 정규식과 맞으면 예외입니다 (예: ^INFRA_). 이름 규칙으로 묶이는 정책에 씁니다."
                keyPlaceholder="정책명 정규식"
                {...exceptionProps('policy_rules', 'pattern')}
              />
              <ExceptionTable title="고정 예외 목록" description="정책명이 정확히 같을 때만 예외입니다." keyPlaceholder="정책명" category="static_list" {...exceptionProps('static_list', 'name')} />
              <DuplicatePolicyTable
                items={duplicates}
                devices={devices}
                onAdd={() => {
                  const today = new Date().toISOString().slice(0, 10)
                  setExceptions('duplicate_policies', [...duplicates, { device_id: 0, name: '', reason: '', registered_at: today, expires_at: '' }])
                }}
                onRemove={(i) => setExceptions('duplicate_policies', duplicates.filter((_, idx) => idx !== i))}
                onUpdate={(i, patch) => setExceptions('duplicate_policies', duplicates.map((item, idx) => idx === i ? { ...item, ...patch } : item))}
                onBulkAdd={(newItems) => setExceptions('duplicate_policies', [...duplicates, ...newItems])}
              />
            </div>
          </Section>

          <Section id="dw-criteria" title="분석 기준" description="정책을 신규·미사용으로 나누는 기간입니다.">
            <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2 max-w-2xl">
              <NumberField path="timeframes.recent_policy_days" label="신규정책 기준" unit="일" min={1} max={3650}
                hint="이 기간 안에 만든 정책은 신규정책으로 분류합니다." />
              <NumberField path="analysis_criteria.unused_threshold_days" label="미사용 기준" unit="일" min={1} max={3650}
                hint="이 기간 동안 hit가 없는 정책은 미사용으로 분류합니다." />
            </div>
          </Section>

          <Section id="dw-parsing" title="신청 정보 인식" description="정책 설명·정책명에서 신청번호, 신청자, 기간을 뽑는 정규식입니다. 위에서부터 차례로 맞춰 보며, 비워 둔 패턴은 건너뜁니다.">
            <div className="space-y-4">
              <TextField path="policy_processing.request_parsing.gsams_3_pattern" label="GSAMS 3.0 설명 패턴" mono
                hint="정책 설명 전체에 맞춥니다. 괄호 그룹 6개가 순서대로 Ruleset ID, 시작일, 종료일, 신청자, 신청번호, MIS ID입니다." />
              <div className="grid gap-x-6 gap-y-4 md:grid-cols-2">
                <TextField path="policy_processing.request_parsing.gsams_1_rulename_pattern" label="GSAMS 1.0 정책명 패턴" mono
                  hint="정책명에 맞춥니다. 첫 번째 괄호 그룹이 신청번호입니다." />
                <TextField path="policy_processing.request_parsing.gsams_1_desc_pattern" label="GSAMS 1.0 신청번호 패턴" mono
                  hint="정책 설명에서 찾습니다. 첫 번째 괄호 그룹에서 '-' 뒤가 신청번호이고, 설명 맨 앞 [시작~종료]를 기간으로 씁니다." />
                <TextField path="policy_processing.request_parsing.gsams_1_user_pattern" label="GSAMS 1.0 신청자 패턴" mono
                  hint="첫 번째 괄호 그룹이 신청자입니다." />
                <TextField path="policy_processing.request_parsing.gsams_1_date_pattern" label="GSAMS 1.0 날짜 패턴" mono
                  hint="설명에서 기간(예: 20240101~20241231)을 찾습니다. 맞은 부분을 ~로 나눠 시작·종료일로 씁니다." />
              </div>
              <ParsingTester requestParsing={(getPath(values, 'policy_processing.request_parsing') ?? {}) as Record<string, unknown>} />
            </div>
          </Section>

          <Section id="dw-markers" title="장비별 판정 기준" description="예외 분류 단계가 쓰는 기준입니다. 거부 기준 정책보다 위에 있는 정책은 모두 인프라 정책으로 보고 예외로 분류합니다.">
            <div className="grid gap-x-8 gap-y-6 lg:grid-cols-2">
              <div className="space-y-4">
                <p className="text-xs font-semibold text-ds-on-surface-variant">Palo Alto</p>
                <TextField path="policy_processing.analysis_markers.paloalto.deny_standard_rule_name" label="표준 거부 정책명" mono
                  hint="이 이름의 정책이 거부 기준 정책입니다." />
                <TextField path="policy_processing.analysis_markers.paloalto.infrastructure_exception_label" label="인프라 정책 표기"
                  hint="거부 기준 정책보다 위에 있는 정책의 예외 칸에 적는 말입니다." />
                <ListField path="policy_processing.analysis_markers.paloalto.infrastructure_prefixes" label="특수 정책명 접두어" rows={4}
                  hint="정책명이 이 접두어로 시작하면 아래 표기로 예외 처리합니다." />
                <TextField path="policy_processing.analysis_markers.paloalto.special_policy_label" label="특수 정책 표기" />
              </div>
              <div className="space-y-4">
                <p className="text-xs font-semibold text-ds-on-surface-variant">SECUI</p>
                <TextField path="policy_processing.analysis_markers.secui.deny_standard_description_keyword" label="거부 정책 설명 키워드"
                  hint="설명에 이 글자가 들어간 정책이 거부 기준 정책입니다." />
                <TextField path="policy_processing.analysis_markers.secui.infrastructure_exception_label" label="인프라 정책 표기"
                  hint="거부 기준 정책보다 위에 있는 정책의 예외 칸에 적는 말입니다." />
              </div>
            </div>
          </Section>

          <Section id="dw-aggregation" title="신청 정보 집계" description="GSAMS에서 받은 신청 정보 파일을 정리하는 방법입니다. 컬럼 이름을 맞추고, 비어 있는 메일 주소를 채웁니다.">
            <div className="grid gap-x-8 gap-y-6 lg:grid-cols-2">
              <ListField path="policy_processing.aggregation.final_columns" label="집계 결과 컬럼" rows={10}
                hint={<>집계 파일에 남길 컬럼을 순서대로 적습니다. <code className="font-mono">REQUEST_ID</code>와 <code className="font-mono">REQUEST_STATUS</code>는 꼭 있어야 합니다.</>} />
              <div className="space-y-6">
                <MapField path="policy_processing.aggregation.column_mapping" label="컬럼 이름 바꾸기"
                  hint="신청 정보 파일의 컬럼 이름이 다르면 집계 컬럼 이름으로 바꿉니다." keyLabel="파일의 컬럼" valueLabel="집계 컬럼" keyPlaceholder="신청번호" valuePlaceholder="REQUEST_ID" />
                <MapField path="policy_processing.aggregation.email_domain_map" label="승인자 메일 도메인 대응"
                  hint="승인자 메일이 비어 있으면 신청자 메일 도메인을 이 표대로 바꿔 채웁니다." keyLabel="신청자 도메인" valueLabel="승인자 도메인" keyPlaceholder="partner.com" valuePlaceholder="samsung.com" />
                <div className="grid gap-4 sm:grid-cols-2">
                  <TextField path="policy_processing.default_email_domain" label="기본 메일 도메인" mono hint="신청자 메일을 만들 때 씁니다." />
                  <TextField path="policy_processing.aggregation.title_bracket_pattern" label="제목 머리말 패턴" mono
                    hint="자동연장 판정이 신청 제목 앞 [머리말]을 찾는 정규식입니다." />
                </div>
              </div>
            </div>
          </Section>

          <Section id="dw-notice" title="공지 파일" description="공지용 엑셀 파일에 넣을 컬럼과 한글 이름입니다.">
            <div className="grid gap-x-8 gap-y-6 lg:grid-cols-3">
              <ListField path="columns.all" label="공지 파일 컬럼" rows={10} hint="공지 파일에 넣을 컬럼을 순서대로 적습니다." />
              <ListField path="columns.no_history" label="이력없음 공지 컬럼" rows={10} hint="신청 이력이 없는 미사용 정책 공지에 넣을 컬럼입니다." />
              <ListField path="columns.date_columns" label="날짜 컬럼" rows={10} hint="날짜 형식(YYYY-MM-DD)으로 바꿀 컬럼입니다." />
            </div>
            <div className="mt-6 max-w-2xl">
              <MapField path="translated_columns" label="컬럼 한글 이름" hint="공지 파일 머리글에 쓸 이름입니다."
                keyLabel="컬럼" valueLabel="머리글" keyPlaceholder="Rule Name" valuePlaceholder="정책명" />
            </div>
          </Section>

          <Section id="dw-files" title="파일·엑셀" description="단계별 결과 파일 이름과 엑셀 서식입니다.">
            <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
              <TextField path="file_management.policy_version_format" label="버전 표기" mono hint="{version} 자리에 숫자가 들어갑니다." />
              <TextField path="file_management.final_version_suffix" label="최종본 표기" mono />
              <TextField path="file_management.default_extension" label="기본 확장자" mono />
              <TextField path="file_extensions.csv" label="CSV 확장자" mono />
              <TextField path="file_naming.request_id_prefix" label="신청번호 파일 접두어" mono />
              <NumberField path="file_management.max_request_types" label="신청 유형 최대 개수" min={1} max={20} />
              <ColorField path="excel_styles.header_fill_color" label="머리글 배경색" />
              <ColorField path="excel_styles.history_fill_color" label="이력 행 배경색" />
            </div>
          </Section>

          <Section id="dw-history" title="변경 이력" description={`저장할 때마다 버전이 남습니다(최근 20개). 누가 언제 무엇을 바꿨는지 보고, 이전 버전으로 되돌릴 수 있습니다.`}>
            <DwConfigHistory onRestore={handleRestore} restoring={restoring} latestIsCurrent={data.status !== 'corrupt'} />
          </Section>

          <Section id="dw-backup" title="백업·복구" description="설정을 JSON 파일로 내려받거나 백업 파일로 되돌립니다. 복구도 새 버전으로 저장돼 이력에서 되돌릴 수 있습니다.">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleExport}
                disabled={exportAction.busy || data.status === 'corrupt'}
                aria-busy={exportAction.busy}
                className="flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-ds-on-surface-variant bg-ds-surface-container border border-ds-outline-variant/30 rounded-lg hover:bg-ds-surface-container-high disabled:opacity-50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40"
              >
                {exportAction.busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
                {exportAction.busy ? '백업 중…' : '백업 받기'}
              </button>
              <button
                type="button"
                onClick={() => importRef.current?.click()}
                disabled={importing}
                className="flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-ds-on-surface-variant bg-ds-surface-container border border-ds-outline-variant/30 rounded-lg hover:bg-ds-surface-container-high disabled:opacity-50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40"
              >
                <Upload className="w-3.5 h-3.5" />
                {importing ? '복구 중…' : '백업 파일로 복구'}
              </button>
              <input ref={importRef} type="file" accept=".json" aria-label="복구할 백업 파일" className="hidden" onChange={handleImport} />
            </div>
          </Section>
        </div>
      </div>

      <SettingsSaveBar
        dirty={dirty}
        saving={saveMutation.isPending}
        blockedReason={blockedReason}
        onSave={() => saveMutation.mutate()}
        onRevert={resetForm}
      />
    </DwFormContext.Provider>
  )
}
