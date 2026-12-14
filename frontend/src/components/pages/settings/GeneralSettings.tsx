import { useId, useMemo, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { getSettings, updateSetting } from '@/api/settings'
import { queryKeys } from '@/api/queryKeys'
import { Checkbox } from '@/components/ui/checkbox'
import { errorMessage } from '@/lib/errorMessage'
import { SettingsSaveBar } from './SettingsSaveBar'
import { useReportDirty } from './dirtyContext'

/**
 * 설정 키별 화면 이름·설명·단위·검증. 서버의 설명은 이름을 되풀이하는 경우가 많아 여기 설명을 우선한다.
 * 목록에 없는 키는 키 이름과 서버 설명을 그대로 보여준다.
 */
const SETTING_META: Record<string, { label: string; help?: string; unit?: string; integerMin?: number; kind?: 'bool' | 'time' }> = {
  sync_parallel_limit: {
    label: '동시에 동기화할 장비 수',
    help: '전체 동기화·스케줄 실행 때 한 번에 몇 대까지 함께 동기화할지 정합니다. 너무 크면 장비와 서버에 부하가 몰립니다.',
    unit: '대',
    integerMin: 1,
  },
  notification_log_retention_days: {
    label: '활동 로그 보관 기간',
    help: '이보다 오래된 활동 로그(알림)는 매일 자정에 자동으로 지워집니다. 정책 변경 이력은 영향을 받지 않습니다.',
    unit: '일',
    integerMin: 1,
  },
  change_summary_enabled: {
    label: '정책 변경 요약 알림',
    help: '매일 정해진 시각에 지난 24시간 동안 바뀐 정책·객체를 장비별로 묶어 알림 하나로 남깁니다.',
    kind: 'bool',
  },
  change_summary_time: {
    label: '변경 요약 알림 시각',
    help: '한국 시간 기준. 저장하면 서버를 다시 켜지 않아도 바로 적용됩니다.',
    kind: 'time',
  },
}

function fieldError(key: string, value: string): string | null {
  if (SETTING_META[key]?.kind === 'time') return /^([01]\d|2[0-3]):[0-5]\d$/.test(value) ? null : '시각을 HH:MM 형식으로 입력하세요.'
  const min = SETTING_META[key]?.integerMin
  if (min === undefined) return null
  if (!/^\d+$/.test(value.trim()) || Number(value) < min) return `${min} 이상의 정수를 입력하세요.`
  return null
}

export function GeneralSettings() {
  const queryClient = useQueryClient()
  const uid = useId()
  const { data: settings = [], isLoading, isError, refetch } = useQuery({ queryKey: queryKeys.settings, queryFn: getSettings })
  // 서버 값 위에 "바꾼 값"만 얹어 둔다 — 서버 값이 다시 로드돼도 편집 중인 값이 덮어써지지 않는다.
  const [edits, setEdits] = useState<Record<string, string>>({})

  // 별도 탭에서 관리하는 키 제외
  const generalSettings = useMemo(
    () => settings.filter((s) => !['risky_ports', 'deletion_workflow_config', 'deletion_workflow_config_history', 'policy_builder_defaults', 'ip_acl_enabled'].includes(s.key)),
    [settings],
  )
  const changedKeys = generalSettings.filter((s) => edits[s.key] !== undefined && edits[s.key] !== s.value).map((s) => s.key)
  const dirty = changedKeys.length > 0
  const invalid = changedKeys.map((k) => fieldError(k, edits[k])).find(Boolean) ?? null
  useReportDirty(dirty)

  const saveMutation = useMutation({
    mutationFn: async () => { for (const key of changedKeys) await updateSetting(key, edits[key]) },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.settings })
      setEdits({})
      toast.success('설정이 저장되었습니다.')
    },
    onError: (e: unknown) => toast.error(errorMessage(e, '설정을 저장하지 못했습니다. 잠시 후 다시 시도하세요.')),
  })

  if (isLoading) return <div className="py-8 text-center text-sm text-ds-on-surface-variant">로딩 중…</div>
  if (isError) {
    return (
      <div role="alert" className="py-8 text-center text-sm text-ds-error">
        설정을 불러오지 못했습니다.{' '}
        <button type="button" onClick={() => refetch()} className="font-semibold underline">다시 시도</button>
      </div>
    )
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); if (dirty && !invalid) saveMutation.mutate() }}>
      <div className="max-w-3xl divide-y divide-ds-outline-variant/25">
        {generalSettings.map((s) => {
          const value = edits[s.key] ?? s.value
          const err = changedKeys.includes(s.key) ? fieldError(s.key, value) : null
          const meta = SETTING_META[s.key]
          const help = meta?.help ?? s.description
          const changed = changedKeys.includes(s.key)
          return (
            <div key={s.key} className="grid gap-x-8 gap-y-2 py-4 first:pt-0 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-start">
              <div>
                <label htmlFor={`${uid}-${s.key}`} className="text-13 font-semibold text-ds-on-surface">{meta?.label ?? s.key}</label>
                {help && <p id={`${uid}-${s.key}-desc`} className="text-xs leading-relaxed text-ds-on-surface-variant mt-0.5">{help}</p>}
              </div>
              <div>
                {meta?.kind === 'bool' ? (
                  <label className="flex h-8 items-center gap-2 text-13 text-ds-on-surface cursor-pointer">
                    <Checkbox
                      id={`${uid}-${s.key}`}
                      checked={value === 'true'}
                      onCheckedChange={(v) => setEdits((prev) => ({ ...prev, [s.key]: v ? 'true' : 'false' }))}
                      aria-describedby={help ? `${uid}-${s.key}-desc` : undefined}
                    />
                    {value === 'true' ? '켜짐' : '꺼짐'}
                  </label>
                ) : (
                <div className="flex items-center gap-2">
                  <input
                    type={meta?.kind === 'time' ? 'time' : undefined}
                    id={`${uid}-${s.key}`}
                    value={value}
                    inputMode={meta?.integerMin !== undefined ? 'numeric' : undefined}
                    onChange={(e) => setEdits((prev) => ({ ...prev, [s.key]: e.target.value }))}
                    aria-invalid={!!err}
                    aria-describedby={help ? `${uid}-${s.key}-desc` : undefined}
                    className={`h-8 px-2.5 text-13 tabular-nums bg-white border rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary aria-[invalid=true]:border-ds-error ${meta?.unit ? 'w-24 text-right' : meta?.kind === 'time' ? 'w-32' : 'w-64'} ${changed ? 'border-status-warn-line' : 'border-ds-outline-variant/30'}`}
                  />
                  {meta?.unit && <span className="text-13 text-ds-on-surface-variant">{meta.unit}</span>}
                </div>
                )}
                {err && <p className="mt-1 text-xs text-ds-error">{err}</p>}
              </div>
            </div>
          )
        })}
        {generalSettings.length === 0 && <p className="py-6 text-center text-sm text-ds-on-surface-variant">표시할 일반 설정이 없습니다.</p>}
      </div>
      <SettingsSaveBar dirty={dirty} saving={saveMutation.isPending} blockedReason={invalid} onSave={() => saveMutation.mutate()} onRevert={() => setEdits({})} />
    </form>
  )
}
