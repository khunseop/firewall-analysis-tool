import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { ArrowRight, Loader2, Search } from 'lucide-react'
import { apiClient } from '@/api/client'
import { PageHeader } from '@/components/shared/PageHeader'
import { DeviceSelector } from '@/components/shared/DeviceSelector'
import { Button } from '@/components/ui/button'
import { useDeviceStore } from '@/store/deviceStore'
import { errorMessage } from '@/lib/errorMessage'
import { cn } from '@/lib/utils'

// ─── API ─────────────────────────────────────────────────────────────────────

interface PolicyBrief {
  id: number
  device_id: number
  vsys: string | null
  seq: number | null
  rule_name: string
  action: string
  from_zone: string | null
  to_zone: string | null
  source: string
  destination: string
  service: string
  application: string | null
  user: string | null
  needs_check: string[]
}

interface DeviceResult {
  device_id: number
  device_name: string
  status: 'allow' | 'deny' | 'none'
  policy: PolicyBrief | null
  more_matches: number
  partial: PolicyBrief[]
}

interface Combo {
  source: string
  destination: string
  service: string
  results: DeviceResult[]
}

interface CheckResponse {
  combos: Combo[]
  invalid: string[]
  truncated: boolean
}

interface CheckRequest {
  device_ids: number[]
  sources: string[]
  destinations: string[]
  services: string[]
}

async function checkRequest(req: CheckRequest): Promise<CheckResponse> {
  const res = await apiClient.post<CheckResponse>('/firewall/request-check', req)
  return res.data
}

// ─── 화면 ─────────────────────────────────────────────────────────────────────

const FIELD =
  'w-full min-h-[84px] rounded-lg border border-input bg-background px-2.5 py-1.5 text-13 font-mono leading-relaxed placeholder:font-sans placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 resize-y'

const STATUS_LABEL: Record<DeviceResult['status'], string> = { allow: '허용', deny: '차단', none: '정책 없음' }
const STATUS_CHIP: Record<DeviceResult['status'], string> = {
  allow: 'bg-status-ok-bg text-status-ok',
  deny: 'bg-status-danger-bg text-status-danger',
  none: 'bg-ds-surface-container-low text-ds-on-surface-variant',
}

function lines(v: string) {
  return v.split(/[\n,]/).map((x) => x.trim()).filter(Boolean)
}

function zones(p: PolicyBrief) {
  if (!p.from_zone && !p.to_zone) return null
  return `${p.from_zone || 'any'} → ${p.to_zone || 'any'}`
}

function PolicyCell({ p }: { p: PolicyBrief }) {
  const z = zones(p)
  return (
    <div className="min-w-0">
      <div className="flex items-baseline gap-1.5">
        {p.seq != null && <span className="text-11 text-ds-on-surface-muted tabular-nums">#{p.seq}</span>}
        <span className="font-mono text-13 text-ds-on-surface truncate" title={p.rule_name}>{p.rule_name}</span>
        {p.vsys && <span className="text-11 text-ds-on-surface-muted">{p.vsys}</span>}
      </div>
      <div className="text-11 text-ds-on-surface-variant truncate" title={`${p.source} → ${p.destination} · ${p.service}`}>
        {z && <span className="mr-1.5">{z}</span>}
        <span className="font-mono">{p.source} → {p.destination} · {p.service}</span>
      </div>
    </div>
  )
}

function NeedsCheck({ reasons }: { reasons: string[] }) {
  if (reasons.length === 0) return <span className="text-11 text-ds-on-surface-muted">—</span>
  return (
    <ul className="space-y-0.5">
      {reasons.map((r) => (
        <li key={r} className="text-11 text-status-warn">{r}</li>
      ))}
    </ul>
  )
}

function ComboResult({ combo, multi }: { combo: Combo; multi: boolean }) {
  const counts = { allow: 0, deny: 0, none: 0 }
  for (const r of combo.results) counts[r.status]++
  const matched = combo.results.filter((r) => r.status !== 'none')
  const withPartial = combo.results.filter((r) => r.status === 'none' && r.partial.length > 0)
  const bare = combo.results.filter((r) => r.status === 'none' && r.partial.length === 0)

  return (
    <section className="card rounded-xl overflow-clip">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 py-3 border-b border-ds-outline-variant/20">
        <h2 className="flex items-center gap-1.5 font-mono text-13 font-semibold text-ds-on-surface">
          {combo.source}
          <ArrowRight className="w-3.5 h-3.5 text-ds-on-surface-muted" aria-hidden="true" />
          {combo.destination}
          <span className="font-sans font-normal text-ds-on-surface-muted">·</span>
          {combo.service}
        </h2>
        <div className="flex items-center gap-1.5 ml-auto">
          {(['allow', 'deny', 'none'] as const).map((s) => counts[s] > 0 && (
            <span key={s} className={cn('inline-flex items-center h-6 px-2 rounded-full text-11 font-semibold', STATUS_CHIP[s])}>
              {STATUS_LABEL[s]} {counts[s]}대
            </span>
          ))}
        </div>
      </header>

      {matched.length > 0 && (
        <table className="w-full text-13 table-fixed">
          <thead>
            <tr className="text-left text-11 font-semibold text-ds-on-surface-variant bg-ds-surface-container-low/60">
              <th className="w-44 px-4 py-2 font-semibold">장비</th>
              <th className="w-24 px-2 py-2 font-semibold">판정</th>
              <th className="px-2 py-2 font-semibold">가장 먼저 걸리는 정책</th>
              <th className="w-72 px-4 py-2 font-semibold">확인할 점</th>
            </tr>
          </thead>
          <tbody>
            {matched.map((r) => (
              <tr key={r.device_id} className="border-t border-ds-outline-variant/15 align-top">
                <td className="px-4 py-2.5 font-medium text-ds-on-surface truncate" title={r.device_name}>{r.device_name}</td>
                <td className="px-2 py-2.5">
                  <span className={cn('inline-flex items-center h-6 px-2 rounded-full text-11 font-semibold', STATUS_CHIP[r.status])}>
                    {STATUS_LABEL[r.status]}
                  </span>
                </td>
                <td className="px-2 py-2.5">
                  {r.policy && <PolicyCell p={r.policy} />}
                  {r.more_matches > 0 && (
                    <div className="text-11 text-ds-on-surface-muted mt-0.5">아래에 포함하는 정책 {r.more_matches}개 더</div>
                  )}
                </td>
                <td className="px-4 py-2.5"><NeedsCheck reasons={r.policy?.needs_check ?? []} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {withPartial.length > 0 && (
        <div className="border-t border-ds-outline-variant/20">
          <p className="px-4 pt-3 pb-1 text-xs text-ds-on-surface-variant">
            포함하는 정책은 없지만 일부만 겹치는 허용 정책 — 기존 정책을 넓혀 쓸 수 있는지 참고하세요.
          </p>
          <ul>
            {withPartial.map((r) => (
              <li key={r.device_id} className="flex gap-4 px-4 py-2 border-t border-ds-outline-variant/10 first:border-t-0">
                <span className="w-44 shrink-0 text-13 font-medium text-ds-on-surface truncate" title={r.device_name}>{r.device_name}</span>
                <div className="min-w-0 flex-1 space-y-1.5">
                  {r.partial.map((p) => <PolicyCell key={p.id} p={p} />)}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {bare.length > 0 && (
        <p className="px-4 py-2.5 border-t border-ds-outline-variant/20 text-xs text-ds-on-surface-variant">
          <span className="font-semibold">걸리는 정책 없음 {bare.length}대</span>
          <span className="text-ds-on-surface-muted"> — 기본 동작(보통 차단)을 따릅니다</span>
          {(bare.length <= 12 || !multi) && (
            <span className="block mt-0.5 text-ds-on-surface-muted truncate" title={bare.map((r) => r.device_name).join(', ')}>
              {bare.map((r) => r.device_name).join(', ')}
            </span>
          )}
        </p>
      )}
    </section>
  )
}

export function RequestCheckPage() {
  const selectedIds = useDeviceStore((s) => s.selectedIds)
  const [src, setSrc] = useState('')
  const [dst, setDst] = useState('')
  const [svc, setSvc] = useState('')
  const mutation = useMutation({ mutationFn: checkRequest })

  const canRun = selectedIds.length > 0 && lines(src).length > 0 && lines(dst).length > 0 && !mutation.isPending
  const run = () => {
    if (!canRun) return
    mutation.mutate({ device_ids: selectedIds, sources: lines(src), destinations: lines(dst), services: lines(svc) })
  }
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault()
      run()
    }
  }

  const data = mutation.data
  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="신청 검토"
        description="출발지·목적지·서비스를 넣으면 장비마다 이미 허용되어 있는지, 어느 정책에 걸리는지 보여 줍니다."
        docSlug="request-check"
      />

      <div className="card rounded-xl p-4 flex flex-col gap-3" onKeyDown={onKeyDown}>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs font-semibold text-ds-on-surface-variant">출발지 IP</span>
            <textarea className={FIELD} value={src} onChange={(e) => setSrc(e.target.value)} placeholder={'10.1.1.5\n10.1.2.0/24'} />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs font-semibold text-ds-on-surface-variant">목적지 IP</span>
            <textarea className={FIELD} value={dst} onChange={(e) => setDst(e.target.value)} placeholder={'10.2.2.2'} />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs font-semibold text-ds-on-surface-variant">서비스 <span className="font-normal text-ds-on-surface-muted">(비우면 모든 서비스)</span></span>
            <textarea className={FIELD} value={svc} onChange={(e) => setSvc(e.target.value)} placeholder={'tcp/443\nudp/53'} />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <DeviceSelector />
          <span className="text-11 text-ds-on-surface-muted">줄바꿈·쉼표로 여러 개 · 조합은 최대 50개 · Ctrl+Enter로 검토</span>
          <Button className="ml-auto" onClick={run} disabled={!canRun}>
            {mutation.isPending ? <Loader2 className="animate-spin" /> : <Search />}
            검토
          </Button>
        </div>
      </div>

      {mutation.isError && (
        <p className="text-13 text-status-danger">{errorMessage(mutation.error, '검토하지 못했습니다. 잠시 후 다시 시도하세요.')}</p>
      )}

      {data && (
        <div className="flex flex-col gap-4">
          {data.invalid.length > 0 && (
            <p className="text-13 text-status-warn">해석할 수 없어 뺀 값: <span className="font-mono">{data.invalid.join(', ')}</span></p>
          )}
          {data.truncated && (
            <p className="text-13 text-status-warn">조합이 50개를 넘어 앞의 50개만 검토했습니다.</p>
          )}
          {data.combos.length === 0 && data.invalid.length === 0 && (
            <p className="text-13 text-ds-on-surface-variant">검토할 조합이 없습니다.</p>
          )}
          {data.combos.map((c, i) => (
            <ComboResult key={i} combo={c} multi={data.combos.length > 1} />
          ))}
          {data.combos.length > 0 && (
            <p className="text-11 text-ds-on-surface-muted">
              존(zone)은 따지지 않습니다. 걸린 정책의 존이 실제 경로와 맞는지 확인하세요. 마지막 동기화 시점 기준입니다.
            </p>
          )}
        </div>
      )}
    </div>
  )
}
