import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import type { ColDef, GridReadyEvent } from '@ag-grid-community/core'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog'
import { AgGridWrapper, type AgGridWrapperHandle } from '@/components/shared/AgGridWrapper'
import { rowIdFromId } from '@/lib/utils'
import { getPolicies, type Policy } from '@/api/firewall'
import { queryKeys } from '@/api/queryKeys'

function buildColumnDefs(warnIds?: Set<number>, showDisabled?: boolean): ColDef<Policy>[] {
  return [
    { field: 'seq', headerName: '순번', width: 70 },
    {
      field: 'rule_name', headerName: '정책명', width: 220,
      cellRenderer: (p: { value: string; data: Policy }) =>
        warnIds?.has(p.data.id) || (showDisabled && !p.data.enable) ? (
          <span className="flex items-center gap-1">
            {p.value}
            {warnIds?.has(p.data.id) && <span className="text-11 font-semibold text-ds-error" title="이 정책은 삭제 대기중입니다.">삭제예정</span>}
            {showDisabled && !p.data.enable && <span className="text-11 font-semibold text-ds-on-surface-variant" title="비활성 정책입니다.">비활성</span>}
          </span>
        ) : p.value,
    },
    { field: 'action', headerName: '액션', width: 80 },
    { field: 'source', headerName: '출발지', width: 220 },
    { field: 'destination', headerName: '목적지', width: 220 },
    { field: 'service', headerName: '서비스', width: 160 },
  ]
}

interface PolicyGridPickerMultiProps {
  deviceId: number | null
  mode: 'multi'
  value: number[]
  onChange: (ids: number[]) => void
  placeholder?: string
  /** 이미 삭제 대기중인 정책 id — 목록에 "삭제예정" 표시만 하고 선택은 막지 않는다. */
  warnIds?: Set<number>
  /** 비활성 정책도 목록에 포함한다(기본: 제외). 영향분석 대상은 활성 정책만 가능하지만 배치 기준 정책은 비활성도 가능하다. */
  includeDisabled?: boolean
}
interface PolicyGridPickerSingleProps {
  deviceId: number | null
  mode: 'single'
  value: number | null
  onChange: (id: number | null) => void
  placeholder?: string
  /** 이미 삭제 대기중인 정책 id — 목록에 "삭제예정" 표시만 하고 선택은 막지 않는다. */
  warnIds?: Set<number>
  includeDisabled?: boolean
}
type PolicyGridPickerProps = PolicyGridPickerMultiProps | PolicyGridPickerSingleProps

export function PolicyGridPicker(props: PolicyGridPickerProps) {
  const { deviceId, mode, placeholder, warnIds, includeDisabled } = props
  const columnDefs = useMemo(() => buildColumnDefs(warnIds, includeDisabled), [warnIds, includeDisabled])
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [pendingMulti, setPendingMulti] = useState<number[]>([])
  const [pendingSingle, setPendingSingle] = useState<number | null>(null)
  const gridRef = useRef<AgGridWrapperHandle>(null)

  const { data: rawPolicies = [], isLoading } = useQuery({
    queryKey: queryKeys.policiesRaw(deviceId),
    queryFn: () => getPolicies(deviceId!),
    enabled: !!deviceId && open,
    staleTime: 60_000,
  })
  // 비활성화된 정책은 영향분석 기준/대상으로 사용할 수 없으므로 기본적으로 선택 목록에서 제외
  const policies = useMemo(() => (includeDisabled ? rawPolicies : rawPolicies.filter((p) => p.enable)), [rawPolicies, includeDisabled])

  useEffect(() => {
    if (!open) return
    setSearch('')
    if (mode === 'multi') setPendingMulti(props.value)
    else setPendingSingle(props.value)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const handleGridReady = (e: GridReadyEvent<Policy>) => {
    if (mode !== 'multi') return
    e.api.forEachNode((node) => {
      if (node.data && pendingMulti.includes(node.data.id)) node.setSelected(true)
    })
  }

  const selectedLabel = useMemo(() => {
    if (mode === 'multi') {
      return props.value.length > 0 ? `${props.value.length}개 정책 선택됨` : (placeholder ?? '정책 선택…')
    }
    const p = policies.find((p) => p.id === props.value)
    if (!p) return placeholder ?? '기준 정책 선택…'
    return warnIds?.has(p.id) ? `[${p.seq}] ${p.rule_name} (삭제예정)` : `[${p.seq}] ${p.rule_name}`
  }, [mode, props.value, policies, placeholder, warnIds])

  const handleConfirm = () => {
    if (mode === 'multi') props.onChange(pendingMulti)
    else props.onChange(pendingSingle)
    setOpen(false)
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        disabled={!deviceId}
        className="w-full h-8 px-2.5 text-13 text-left bg-ds-surface-container-low border border-ds-outline-variant/30 rounded-lg hover:border-ds-tertiary/40 disabled:opacity-50 truncate"
      >
        {selectedLabel}
      </button>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-4xl bg-ds-surface-container-lowest">
          <DialogHeader>
            <DialogTitle className="font-headline text-ds-on-surface">
              {mode === 'multi' ? '이동할 정책 선택' : '기준 정책 선택'}
            </DialogTitle>
          </DialogHeader>

          <div className="flex items-center gap-1.5 bg-ds-surface-container-low rounded-lg px-2.5 py-1.5 mb-2 focus-within:ring-2 focus-within:ring-ds-tertiary/40">
            <Search className="w-3.5 h-3.5 text-ds-on-surface-variant shrink-0" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="정책명, 출발지, 목적지 검색…"
              aria-label="정책 검색"
              className="flex-1 text-13 bg-transparent outline-none text-ds-on-surface placeholder:text-ds-on-surface-muted"
            />
          </div>

          <AgGridWrapper<Policy>
            ref={gridRef}
            columnDefs={columnDefs}
            rowData={policies}
            getRowId={rowIdFromId}
            quickFilterText={search}
            height={420}
            rowSelection={mode === 'multi' ? { mode: 'multiRow', checkboxes: true, headerCheckbox: true, selectAll: 'filtered' } : undefined}
            onSelectionChanged={mode === 'multi' ? (rows) => setPendingMulti(rows.map((r) => r.id)) : undefined}
            onGridReady={handleGridReady}
            onRowClicked={mode === 'single' ? (e) => setPendingSingle(e.data?.id ?? null) : undefined}
            getRowStyle={mode === 'single' ? (p) => (p.data?.id === pendingSingle ? { backgroundColor: 'rgba(0,150,136,0.08)' } : undefined) : undefined}
            noRowsText={isLoading ? '불러오는 중…' : '정책이 없습니다'}
          />

          <DialogFooter>
            <button type="button" onClick={() => setOpen(false)} className="h-8 px-3 text-13 font-semibold text-ds-on-surface-variant hover:text-ds-on-surface transition-colors">취소</button>
            <button type="button" onClick={handleConfirm} className="h-8 px-3 text-13 font-semibold text-ds-on-tertiary btn-primary-gradient rounded-lg">
              {mode === 'multi' ? `선택 완료 (${pendingMulti.length})` : '선택 완료'}
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
