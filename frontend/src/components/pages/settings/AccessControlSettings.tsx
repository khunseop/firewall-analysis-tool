import { useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Plus, Trash2, UserPlus } from 'lucide-react'
import { getAccessControl, updateAccessControl, type AccessControlConfig } from '@/api/accessControl'
import { queryKeys } from '@/api/queryKeys'
import { useConfirm } from '@/components/shared/ConfirmDialog'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { errorMessage } from '@/lib/errorMessage'
import { SettingsSaveBar } from './SettingsSaveBar'
import { useReportDirty } from './dirtyContext'

const INPUT = 'w-full h-8 px-2 text-13 bg-ds-surface-container-lowest border border-ds-outline-variant/20 rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary aria-[invalid=true]:border-ds-error'
const TH = 'px-4 py-2.5 text-11 font-semibold text-ds-on-surface-variant'
const LOOPBACK = new Set(['127.0.0.1', '::1'])

interface Row { id: string; cidr: string; description: string; created_by?: string | null }
interface Draft { enabled: boolean; rows: Row[] }

function fromServer(data: AccessControlConfig | undefined): Draft {
  return {
    enabled: data?.enabled ?? false,
    rows: (data?.rules ?? []).map((r, i) => ({ id: `s-${i}`, cidr: r.cidr, description: r.description, created_by: r.created_by })),
  }
}

function sameDraft(a: Draft, b: Draft) {
  if (a.enabled !== b.enabled || a.rows.length !== b.rows.length) return false
  return a.rows.every((r, i) => r.cidr.trim() === b.rows[i].cidr && r.description.trim() === b.rows[i].description)
}

/** 화면에서 바로 알 수 있는 실수만 막는다. IP 형식과 잠김 여부는 서버가 최종 판단한다. */
function rowError(cidr: string): string | null {
  const v = cidr.trim()
  if (!v) return 'IP나 대역을 입력하세요.'
  if (!/^[0-9a-fA-F:.]+(\/\d{1,3})?$/.test(v)) return '예: 10.1.2.3 또는 10.1.0.0/16'
  return null
}

export function AccessControlSettings() {
  const queryClient = useQueryClient()
  const { confirm, ConfirmDialogElement } = useConfirm()
  const { data, isLoading, isError, refetch } = useQuery({ queryKey: queryKeys.accessControl, queryFn: getAccessControl })
  const server = useMemo(() => fromServer(data), [data])
  const [draft, setDraft] = useState<Draft | null>(null)
  const nextId = useRef(0)
  const current = draft ?? server
  const dirty = draft !== null && !sameDraft(draft, server)
  const errors = current.rows.map((r) => (dirty ? rowError(r.cidr) : null))
  const myIp = data?.my_ip ?? null
  const myIpListed = !!myIp && current.rows.some((r) => r.cidr.trim() === myIp || r.cidr.trim() === `${myIp}/32` || r.cidr.trim() === `${myIp}/128`)
  const blockedReason = errors.some(Boolean) ? '허용 목록 입력을 확인하세요.'
    : current.enabled && current.rows.length === 0 ? '켜려면 허용할 IP를 한 줄 이상 넣으세요.'
    : null
  useReportDirty(dirty)

  const saveMutation = useMutation({
    mutationFn: () => updateAccessControl({
      enabled: current.enabled,
      rules: current.rows.map((r) => ({ cidr: r.cidr.trim(), description: r.description.trim() })),
    }),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.accessControl, saved)
      setDraft(null)
      toast.success(saved.enabled ? `접속 제한을 저장했습니다. 허용 목록 ${saved.rules.length}줄이 바로 적용됩니다.` : '접속 제한을 껐습니다.')
    },
    onError: (e: unknown) => toast.error(errorMessage(e, '접속 제한을 저장하지 못했습니다. 잠시 후 다시 시도하세요.')),
  })

  const edit = (fn: (prev: Draft) => Draft) => setDraft(fn(current))
  const updateRow = (id: string, patch: Partial<Row>) => edit((d) => ({ ...d, rows: d.rows.map((r) => (r.id === id ? { ...r, ...patch } : r)) }))
  const addRow = (cidr = '', description = '') => edit((d) => ({ ...d, rows: [...d.rows, { id: `n-${nextId.current++}`, cidr, description }] }))
  const removeRow = (id: string) => edit((d) => ({ ...d, rows: d.rows.filter((r) => r.id !== id) }))

  const handleSave = async () => {
    const ok = await confirm({
      title: current.enabled ? '접속 제한 저장' : '접속 제한 끄기',
      description: current.enabled
        ? `저장하는 즉시 허용 목록 ${current.rows.length}줄에 없는 IP의 화면·API 접속이 모두 막힙니다. 이미 열려 있는 다른 사람의 화면도 다음 요청부터 막힙니다. 서버 PC 자신(127.0.0.1)은 항상 접속할 수 있습니다.`
        : '저장하면 모든 IP에서 다시 접속할 수 있습니다. 허용 목록은 지워지지 않고 남습니다.',
      confirmLabel: '저장',
      variant: current.enabled ? 'destructive' : undefined,
    })
    if (ok) saveMutation.mutate()
  }

  if (isLoading) return <div className="py-8 text-center text-sm text-ds-on-surface-variant">로딩 중…</div>
  if (isError) {
    return (
      <div role="alert" className="py-8 text-center text-sm text-ds-error">
        접속 제한 설정을 불러오지 못했습니다.{' '}
        <button type="button" onClick={() => refetch()} className="font-semibold underline">다시 시도</button>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {ConfirmDialogElement}
      <p className="text-13 text-ds-on-surface-variant">
        켜면 아래 목록에 있는 IP·대역에서만 FAT 화면과 API에 접속할 수 있습니다. 로그인보다 먼저 검사하며, 서버 PC 자신(127.0.0.1)은 항상 허용됩니다.
      </p>

      {data?.emergency_disabled && (
        <p role="alert" className="rounded-lg border border-status-warn-line bg-status-warn-bg px-3 py-2 text-xs text-status-warn">
          서버 설정으로 제한이 해제되어 있어, 여기서 켜도 제한이 적용되지 않습니다.
        </p>
      )}

      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <label className="flex h-8 items-center gap-2 text-13 font-semibold text-ds-on-surface cursor-pointer">
          <Checkbox checked={current.enabled} onCheckedChange={(v) => edit((d) => ({ ...d, enabled: !!v }))} />
          접속 제한 사용
        </label>
        <div className="flex items-center gap-2 text-xs text-ds-on-surface-variant">
          <span>내 IP <span className="font-mono text-ds-on-surface">{myIp ?? '알 수 없음'}</span></span>
          {myIp && !myIpListed && (
            <Button type="button" size="sm" variant="outline" onClick={() => addRow(myIp, '내 PC')}>
              <UserPlus className="w-3.5 h-3.5" />
              내 IP 추가
            </Button>
          )}
          {myIp && myIpListed && <span className="text-status-ok">목록에 있음</span>}
        </div>
      </div>

      {myIp && LOOPBACK.has(myIp) && (
        <p className="text-xs text-ds-on-surface-variant">
          지금 접속이 127.0.0.1로 보입니다. 서버 PC에서 직접 열었거나, Vite 개발 서버·리버스 프록시를 거친 경우입니다. 프록시를 거치면 다른 PC도 모두 127.0.0.1로 보여 제한이 효과가 없습니다.
        </p>
      )}

      <div className="overflow-x-auto rounded-lg border border-ds-outline-variant/8">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-ds-outline-variant/8 bg-ds-surface-container-low/30">
              <th className={`${TH} w-64`}>IP 또는 대역</th>
              <th className={TH}>설명</th>
              <th className={`${TH} w-28`}>등록자</th>
              <th className="px-4 py-2.5 w-12"><span className="sr-only">삭제</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ds-outline-variant/8">
            {current.rows.map((row, idx) => (
              <tr key={row.id} className="align-top hover:bg-ds-surface-container-low/20">
                <td className="px-4 py-2">
                  <input
                    aria-label={`${idx + 1}번째 IP 또는 대역`}
                    aria-invalid={!!errors[idx]}
                    value={row.cidr}
                    onChange={(e) => updateRow(row.id, { cidr: e.target.value })}
                    placeholder="예: 10.1.2.3, 10.1.0.0/16"
                    className={`${INPUT} font-mono`}
                  />
                  {errors[idx] && <p className="mt-1 text-xs text-ds-error">{errors[idx]}</p>}
                </td>
                <td className="px-4 py-2">
                  <input
                    aria-label={`${idx + 1}번째 설명`}
                    value={row.description}
                    onChange={(e) => updateRow(row.id, { description: e.target.value })}
                    placeholder="예: 보안팀 사무실"
                    className={INPUT}
                  />
                </td>
                <td className="px-4 py-2 h-12 text-xs text-ds-on-surface-variant align-middle">{row.created_by ?? '—'}</td>
                <td className="px-4 py-2 text-right">
                  <button
                    type="button"
                    onClick={() => removeRow(row.id)}
                    aria-label={`${idx + 1}번째 허용 대역 삭제`}
                    title="삭제"
                    className="p-1.5 rounded hover:bg-ds-error/10 text-ds-error transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </td>
              </tr>
            ))}
            {current.rows.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-8 text-center text-sm text-ds-on-surface-variant">
                  허용 목록이 비어 있습니다. <strong className="font-semibold text-ds-on-surface">내 IP 추가</strong>부터 시작하세요.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <Button type="button" variant="outline" onClick={() => addRow()}>
        <Plus className="w-3.5 h-3.5" />
        IP·대역 추가
      </Button>

      <SettingsSaveBar
        dirty={dirty}
        saving={saveMutation.isPending}
        blockedReason={blockedReason}
        onSave={handleSave}
        onRevert={() => setDraft(null)}
      />
    </div>
  )
}
