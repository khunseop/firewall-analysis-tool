import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { comparePolicies, type PolicyFieldDiff, type SourcedValue } from '@/api/policyBuilder'
import { queryKeys } from '@/api/queryKeys'
import { errorMessage } from '@/lib/errorMessage'

export interface CompareRow {
  id: number
  rule_name: string
  seq: number | null
  _pendingStatus?: string
}

interface Props {
  deviceId: number
  /** 편집모드면 대기 변경(신규·수정)을 반영해 비교한다 */
  applyPending: boolean
  /** 선택한 순서대로. 첫 행이 기본 A */
  rows: CompareRow[]
  onClose: () => void
}

// A/B 구분 틴트만 쓴다 — 좋고 나쁨으로 읽히는 색(빨강·초록)은 쓰지 않는다.
const A_TINT = 'bg-sky-50 border-sky-200'
const B_TINT = 'bg-violet-50 border-violet-200'

const rowLabel = (r: CompareRow) =>
  `${r.rule_name}${r._pendingStatus === 'new' ? ' (신규 대기)' : r.seq != null ? ` (#${r.seq})` : ''}`
  + (r._pendingStatus === 'modified' ? ' · 수정 대기 반영' : '')

/** 정책 A 하나와 나머지(B)를 필드별로 비교해 A에만 / 공통 / B에만을 보여준다. 판정은 하지 않는다. */
export function PolicyCompareDialog({ deviceId, applyPending, rows, onClose }: Props) {
  const [aId, setAId] = useState<number>(rows[0].id)
  const bIds = useMemo(() => rows.filter((r) => r.id !== aId).map((r) => r.id), [rows, aId])
  const bTag = useMemo(() => new Map(bIds.map((id, i) => [id, `B${i + 1}`])), [bIds])
  const nameOf = useMemo(() => new Map(rows.map((r) => [r.id, r.rule_name])), [rows])

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.policyCompare(deviceId, aId, bIds, applyPending),
    queryFn: () => comparePolicies(deviceId, aId, bIds, applyPending),
    enabled: bIds.length > 0,
    // 편집모드에서 정책을 고친 뒤 다시 열면 항상 새로 계산한다(이전 결과를 보여주지 않음).
    staleTime: 0,
    gcTime: 0,
  })

  const sourceChips = (v: SourcedValue) => bIds.length > 1 && (
    <span className="ml-1 inline-flex gap-0.5">
      {v.sources.map((id) => (
        <span key={id} title={nameOf.get(id)} className="px-1 rounded bg-violet-100 text-violet-800 text-[10px] font-semibold">
          {bTag.get(id) ?? id}
        </span>
      ))}
    </span>
  )

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="max-w-5xl max-h-[85vh] overflow-hidden flex flex-col p-0">
        <DialogHeader className="px-6 pt-6 pb-4 border-b border-ds-outline-variant/10 shrink-0 space-y-2">
          <DialogTitle className="text-base font-bold font-headline">정책 비교</DialogTitle>
          <div className="flex flex-wrap items-start gap-x-6 gap-y-2 text-xs">
            <label className="flex items-center gap-2">
              <span className="px-1.5 py-0.5 rounded bg-sky-100 text-sky-800 font-bold">A</span>
              <select
                value={aId}
                onChange={(e) => setAId(Number(e.target.value))}
                aria-label="A로 비교할 정책"
                className="border border-ds-outline-variant/30 rounded px-2 py-1 bg-ds-surface-container-low font-mono"
              >
                {rows.map((r) => <option key={r.id} value={r.id}>{rowLabel(r)}</option>)}
              </select>
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <span className="px-1.5 py-0.5 rounded bg-violet-100 text-violet-800 font-bold">B</span>
              {rows.filter((r) => r.id !== aId).map((r) => (
                <span key={r.id} className="font-mono">
                  {bIds.length > 1 && <span className="text-violet-800 font-semibold mr-1">{bTag.get(r.id)}</span>}
                  {rowLabel(r)}
                </span>
              ))}
            </div>
          </div>
          <p className="text-11 text-ds-on-surface-variant">
            필드별로 비교합니다. 출발지와 목적지의 조합은 따지지 않습니다.
            {bIds.length > 1 && ' B가 여러 개면 B 전체를 합쳐 A와 비교하고, 각 항목 옆에 어느 B에서 왔는지 표시합니다.'}
          </p>
        </DialogHeader>

        <div className="overflow-y-auto flex-1 px-6 py-4 space-y-3">
          {isLoading && <p className="text-xs text-ds-on-surface-variant">비교 중…</p>}
          {error && <p className="text-xs text-ds-error">{errorMessage(error, '정책 비교에 실패했습니다.')}</p>}
          {data?.fields.map((f) => <FieldCard key={`${aId}-${f.field}`} field={f} sourceChips={sourceChips} />)}
        </div>
      </DialogContent>
    </Dialog>
  )
}

function FieldCard({ field, sourceChips }: { field: PolicyFieldDiff; sourceChips: (v: SourcedValue) => React.ReactNode }) {
  const [open, setOpen] = useState(!field.same)
  return (
    <div className="border border-ds-outline-variant/20 rounded-lg">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="w-full flex items-center gap-2 px-3 py-2 text-xs font-bold text-left"
      >
        {open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        {field.label}
        {field.same && <span className="px-1.5 py-0.5 rounded bg-ds-surface-container-high text-ds-on-surface-variant text-[10px] font-semibold">같음</span>}
      </button>
      {open && (
        <div className="px-3 pb-3 space-y-2">
          <DiffRow title="이름" a={field.names.only_a} common={field.names.common} b={field.names.only_b} sourceChips={sourceChips} />
          {field.ranges && (
            <>
              <DiffRow title="범위" a={field.ranges.only_a} common={field.ranges.common} b={field.ranges.only_b} sourceChips={sourceChips} />
              {(field.ranges.unresolved_a.length > 0 || field.ranges.unresolved_b.length > 0) && (
                <p className="text-11 text-ds-on-surface-variant">
                  범위 계산 불가(이름으로만 비교):{' '}
                  {field.ranges.unresolved_a.length > 0 && <span>A — <span className="font-mono">{field.ranges.unresolved_a.join(', ')}</span> </span>}
                  {field.ranges.unresolved_b.length > 0 && (
                    <span>B — {field.ranges.unresolved_b.map((v) => (
                      <span key={v.value} className="font-mono mr-1">{v.value}{sourceChips(v)}</span>
                    ))}</span>
                  )}
                </p>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}

function DiffRow({ title, a, common, b, sourceChips }: {
  title: string; a: string[]; common: SourcedValue[]; b: SourcedValue[]
  sourceChips: (v: SourcedValue) => React.ReactNode
}) {
  const empty = <span className="text-ds-on-surface-variant">—</span>
  return (
    <div className="grid grid-cols-[3rem_1fr_1fr_1fr] gap-2 text-xs">
      <div className="pt-1.5 text-11 font-semibold text-ds-on-surface-variant">{title}</div>
      <Column label="A에만" tint={A_TINT}>
        {a.length ? a.map((v) => <div key={v} className="font-mono break-all">{v}</div>) : empty}
      </Column>
      <Column label="공통" tint="bg-ds-surface-container-low border-ds-outline-variant/20">
        {common.length ? common.map((v) => <div key={v.value} className="font-mono break-all">{v.value}{sourceChips(v)}</div>) : empty}
      </Column>
      <Column label="B에만" tint={B_TINT}>
        {b.length ? b.map((v) => <div key={v.value} className="font-mono break-all">{v.value}{sourceChips(v)}</div>) : empty}
      </Column>
    </div>
  )
}

function Column({ label, tint, children }: { label: string; tint: string; children: React.ReactNode }) {
  return (
    <div className={`border rounded px-2 py-1.5 ${tint} max-h-48 overflow-y-auto`}>
      <div className="text-[10px] font-semibold text-ds-on-surface-variant mb-0.5">{label}</div>
      {children}
    </div>
  )
}
