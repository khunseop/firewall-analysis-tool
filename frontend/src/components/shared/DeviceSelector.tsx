import { useState, useMemo, useRef, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useDeviceStore } from '@/store/deviceStore'
import { listDevices, type Device } from '@/api/devices'
import { cn } from '@/lib/utils'
import { ChevronDown, Search, X, Monitor, Layers } from 'lucide-react'
import { queryKeys } from '@/api/queryKeys'
import { summarizeSelection, NO_SELECTION_LABEL } from '@/lib/deviceSelection'

const VENDOR_DOT: Record<string, string> = {
  paloalto: 'bg-orange-400',
  ngf: 'bg-blue-400',
  mf2: 'bg-cyan-400',
  mock: 'bg-ds-outline',
}

function DeviceItem({ d, selected, single, onSelect }: {
  d: Device; selected: boolean; single: boolean; onSelect: () => void
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={cn(
        'w-full flex items-center gap-2 px-2 py-1.5 rounded-lg text-left transition-colors text-11 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40',
        selected
          ? 'bg-ds-tertiary/8 text-ds-tertiary'
          : 'text-ds-on-surface-variant hover:bg-ds-surface-container-low hover:text-ds-on-surface'
      )}
    >
      {/* multi=체크박스(사각), single=라디오(원형) 표시 */}
      <span className={cn(
        'w-3.5 h-3.5 border shrink-0 flex items-center justify-center',
        single ? 'rounded-full' : 'rounded',
        selected ? 'bg-ds-tertiary border-ds-tertiary' : 'border-ds-outline-variant/40'
      )}>
        {selected && <span className={cn('w-1.5 h-1.5 bg-white', single ? 'rounded-full' : 'rounded-sm')} />}
      </span>
      <span className={cn(
        'w-1.5 h-1.5 rounded-full shrink-0',
        VENDOR_DOT[d.vendor?.toLowerCase()] ?? 'bg-ds-outline'
      )} />
      <span className="truncate font-mono leading-tight">{d.name}</span>
      {d.description && (
        <span className="truncate text-11 text-ds-on-surface-variant shrink-0 max-w-[80px]">{d.description}</span>
      )}
    </button>
  )
}

/** 그룹 머리글 — 누르면 그룹 장비를 모두 선택(일부만 선택된 상태 포함), 모두 선택돼 있으면 모두 해제 */
function GroupHeader({ name, ids, selectedIds, onSetIds, asRow }: {
  name: string; ids: number[]; selectedIds: number[]; onSetIds: (ids: number[]) => void
  /** 검색 결과의 '그룹' 항목으로 쓸 때 — 머리글보다 한 줄 항목처럼 보이게 */
  asRow?: boolean
}) {
  const count = ids.filter((id) => selectedIds.includes(id)).length
  const all = count === ids.length
  const toggle = () => {
    const groupSet = new Set(ids)
    onSetIds(all ? selectedIds.filter((id) => !groupSet.has(id)) : [...selectedIds, ...ids.filter((id) => !selectedIds.includes(id))])
  }
  return (
    <button
      type="button"
      onClick={toggle}
      aria-pressed={all ? true : count > 0 ? 'mixed' : false}
      title={all ? `${name} 그룹 선택 해제` : `${name} 그룹 장비 ${ids.length}대 모두 선택`}
      className={cn(
        'w-full flex items-center gap-2 px-2 text-left text-11 font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 rounded-lg',
        asRow
          ? cn('py-1.5', count > 0 ? 'bg-ds-tertiary/8 text-ds-tertiary' : 'text-ds-on-surface hover:bg-ds-surface-container-low')
          : 'pt-2 pb-0.5 text-ds-on-surface-variant hover:text-ds-tertiary'
      )}
    >
      <span className={cn(
        'w-3.5 h-3.5 border rounded shrink-0 flex items-center justify-center',
        count > 0 ? 'bg-ds-tertiary border-ds-tertiary' : 'border-ds-outline-variant/40'
      )}>
        {all && <span className="w-1.5 h-1.5 bg-white rounded-sm" />}
        {!all && count > 0 && <span className="w-2 h-0.5 bg-white rounded-sm" />}
      </span>
      {asRow && <Layers className="w-3 h-3 shrink-0" aria-hidden="true" />}
      <span className="truncate">{name}{asRow && ' 그룹'}</span>
      <span className="ml-auto tabular-nums font-normal">{count}/{ids.length}</span>
    </button>
  )
}

interface BaseProps {
  mode: 'single' | 'multi'
  selectedIds: number[]
  onSelect: (id: number) => void
  onClear: () => void
  onSelectAll?: (ids: number[]) => void
  /** multi 모드: 그룹 머리글 체크로 그룹 단위 선택/해제 — 선택 목록 전체를 이 값으로 바꾼다 */
  onSetIds?: (ids: number[]) => void
  triggerLabel: string
  /** 버튼에 마우스를 올렸을 때 보여줄 선택 전체 내용 */
  triggerDetail?: string
  showClearInTrigger?: boolean
  /** multi 모드에서 그룹 내 선택 장비를 앞으로 정렬 */
  sortSelectedFirst?: boolean
  /** true면 드롭다운을 열 수 없음(선택 변경 불가) — 편집모드처럼 장비 선택이 고정돼야 하는 화면에서 사용 */
  disabled?: boolean
}

function DeviceDropdownBase({
  mode, selectedIds, onSelect, onClear, onSelectAll, onSetIds, triggerLabel, triggerDetail, showClearInTrigger, sortSelectedFirst, disabled,
}: BaseProps) {
  const single = mode === 'single'
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const containerRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)

  const { data: devices = [] } = useQuery({
    queryKey: queryKeys.devices,
    queryFn: listDevices,
    staleTime: 5 * 60_000,
  })

  useEffect(() => {
    if (!open) return
    const handler = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [open])

  const q = search.trim().toLowerCase()

  const filtered = useMemo(() => {
    if (!q) return devices
    return devices.filter(
      (d) => d.name.toLowerCase().includes(q) || d.ip_address.toLowerCase().includes(q) || (d.group ?? '').toLowerCase().includes(q) || (d.description ?? '').toLowerCase().includes(q)
    )
  }, [devices, q])

  // 검색어가 그룹 이름과 맞으면 그 그룹을 통째로 고를 수 있는 항목으로 따로 보여준다(여러 대 선택에서만)
  const matchedGroups = useMemo(() => {
    if (!q || single || !onSetIds) return []
    const map = new Map<string, number[]>()
    for (const d of devices) {
      if (!d.group || !d.group.toLowerCase().includes(q)) continue
      map.set(d.group, [...(map.get(d.group) ?? []), d.id])
    }
    return Array.from(map.entries())
  }, [devices, q, single, onSetIds])

  const grouped = useMemo(() => {
    if (q) return null
    const map = new Map<string, typeof devices>()
    for (const d of devices) {
      const key = d.group ?? '기타'
      const arr = map.get(key) ?? []
      arr.push(d)
      map.set(key, arr)
    }
    if (sortSelectedFirst) {
      for (const [key, arr] of map) {
        map.set(key, [...arr].sort((a, b) => {
          const aS = selectedIds.includes(a.id) ? 0 : 1
          const bS = selectedIds.includes(b.id) ? 0 : 1
          return aS - bS
        }))
      }
    }
    return map
  }, [devices, q, selectedIds, sortSelectedFirst])

  const allIds = devices.map((d) => d.id)
  const isAllSelected = allIds.length > 0 && allIds.every((id) => selectedIds.includes(id))

  const handleSelect = (id: number) => {
    onSelect(id)
    if (single) {
      setOpen(false)
      setSearch('')
    }
  }

  const renderItem = (d: Device) => (
    <DeviceItem key={d.id} d={d} single={single} selected={selectedIds.includes(d.id)} onSelect={() => handleSelect(d.id)} />
  )

  return (
    <div
      ref={containerRef}
      className="relative"
      onKeyDown={(e) => {
        // Esc로 닫고 트리거로 포커스를 돌려준다
        if (e.key === 'Escape' && open) { e.stopPropagation(); setOpen(false); triggerRef.current?.focus() }
      }}
    >
      <button
        ref={triggerRef}
        type="button"
        aria-expanded={open}
        aria-haspopup="true"
        onClick={() => !disabled && setOpen((v) => !v)}
        disabled={disabled}
        title={disabled ? '편집모드 중에는 장비 선택을 변경할 수 없습니다 — 먼저 편집모드를 종료하세요.' : triggerDetail}
        className={cn(
          'flex items-center gap-2 text-13 font-semibold rounded-lg h-8 px-3 transition-all border',
          disabled
            ? 'opacity-50 cursor-not-allowed text-ds-on-surface-variant border-ds-outline-variant/20 bg-ds-surface-container-low'
            : open
              ? 'bg-ds-tertiary/10 text-ds-tertiary border-ds-tertiary/20'
              : selectedIds.length > 0
                ? 'bg-ds-secondary-container text-ds-tertiary border-ds-tertiary/15 hover:bg-ds-tertiary/10'
                : 'text-ds-tertiary border-ds-tertiary/40 border-dashed bg-ds-tertiary/5 hover:bg-ds-tertiary/10 hover:border-ds-tertiary/60'
        )}
      >
        {single
          ? <Monitor className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
          : <Layers className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />}
        <span className={cn('max-w-[220px] truncate', single && 'font-mono')}>{triggerLabel}</span>
        {!single && selectedIds.length > 1 && (
          <span className="text-11 font-bold bg-ds-tertiary text-white rounded-full px-1.5 py-0.5 leading-none tabular-nums" aria-label={`${selectedIds.length}대`}>
            {selectedIds.length}
          </span>
        )}
        {showClearInTrigger && selectedIds.length > 0 && !disabled && (
          <span
            role="button"
            tabIndex={0}
            aria-label="선택 해제"
            onClick={(e) => { e.stopPropagation(); onClear() }}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); onClear() } }}
            className="shrink-0 hover:text-ds-error transition-colors"
          >
            <X className="w-3 h-3" />
          </span>
        )}
        <ChevronDown className={cn('w-3.5 h-3.5 transition-transform opacity-60', open && 'rotate-180')} />
      </button>

      {open && !disabled && (
        <div role="group" aria-label={single ? '장비 1대 선택' : '장비 여러 대 선택'} className="absolute right-0 top-full mt-2 w-72 bg-white rounded-xl border border-ds-outline-variant/30 shadow-ambient-md z-50">
          <div className="px-3 pt-3 pb-1.5">
            <p className="text-11 font-semibold text-ds-on-surface-variant mb-2">
              {single ? '장비 1대 선택' : '장비 여러 대 선택 · 그룹째 선택 가능'}
            </p>
            <div className="flex items-center gap-1.5 bg-ds-surface-container-low rounded-lg px-2 py-1.5">
              <Search className="w-3 h-3 text-ds-on-surface-variant shrink-0" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={single ? '장비 이름·IP 검색…' : '장비·그룹 이름, IP 검색…'}
                aria-label="장비 검색"
                className="flex-1 text-11 bg-transparent outline-none text-ds-on-surface placeholder:text-ds-on-surface-variant min-w-0"
              />
              {search && (
                <button type="button" onClick={() => setSearch('')} aria-label="검색어 지우기" className="shrink-0">
                  <X className="w-3 h-3 text-ds-on-surface-variant hover:text-ds-on-surface" />
                </button>
              )}
            </div>
          </div>

          <div className={cn('max-h-[240px] overflow-y-auto px-2', single ? 'pb-2' : 'pb-1')}>
            {matchedGroups.length > 0 && onSetIds && (
              <div className="pt-1.5 pb-1 mb-1 border-b border-ds-outline-variant/15">
                <p className="text-10 font-semibold text-ds-on-surface-muted px-2 pb-0.5">그룹</p>
                {matchedGroups.map(([name, ids]) => (
                  <GroupHeader key={name} name={name} ids={ids} selectedIds={selectedIds} onSetIds={onSetIds} asRow />
                ))}
                <p className="text-10 font-semibold text-ds-on-surface-muted px-2 pt-1.5 pb-0.5">장비</p>
              </div>
            )}
            {filtered.length === 0 && devices.length === 0 ? (
              <p className="text-xs text-ds-on-surface-variant text-center py-3 italic">장비가 없습니다</p>
            ) : filtered.length === 0 && q ? (
              <p className="text-xs text-ds-on-surface-variant text-center py-3 italic">검색 결과 없음</p>
            ) : grouped ? (
              Array.from(grouped.entries()).map(([groupName, groupDevices]) => (
                <div key={groupName}>
                  {grouped.size > 1 && (!single && onSetIds ? (
                    <GroupHeader
                      name={groupName}
                      ids={groupDevices.map((d) => d.id)}
                      selectedIds={selectedIds}
                      onSetIds={onSetIds}
                    />
                  ) : (
                    <p className="text-11 font-semibold text-ds-on-surface-variant px-2 pt-2 pb-0.5">{groupName}</p>
                  ))}
                  {groupDevices.map(renderItem)}
                </div>
              ))
            ) : (
              filtered.map(renderItem)
            )}
          </div>

          {!single && (
            <div className="flex items-center gap-1 px-2 pb-2 pt-1 border-t border-ds-outline-variant/10">
              <button
                onClick={() => (isAllSelected ? onClear() : onSelectAll?.(allIds))}
                className="flex-1 text-11 font-semibold text-ds-on-surface-variant hover:text-ds-tertiary transition-colors py-1 rounded hover:bg-ds-tertiary/5"
              >
                {isAllSelected ? '전체 해제' : '전체 선택'}
              </button>
              <span className="text-ds-outline-variant/30">|</span>
              <button
                onClick={onClear}
                disabled={selectedIds.length === 0}
                className="flex-1 text-11 font-semibold text-ds-on-surface-variant hover:text-ds-error transition-colors py-1 rounded hover:bg-ds-error/5 disabled:opacity-40 disabled:cursor-not-allowed"
              >
                초기화
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

/** 멀티 선택 — 전역 deviceStore와 연동 */
export function DeviceSelector({ disabled }: { disabled?: boolean } = {}) {
  const { selectedIds, toggleId, clearSelection, selectAll, setSelectedIds } = useDeviceStore()
  const { data: devices = [] } = useQuery({ queryKey: queryKeys.devices, queryFn: listDevices, staleTime: 5 * 60_000 })
  const summary = summarizeSelection(devices, selectedIds)
  return (
    <DeviceDropdownBase
      mode="multi"
      selectedIds={selectedIds}
      onSelect={toggleId}
      onClear={clearSelection}
      onSelectAll={selectAll}
      onSetIds={setSelectedIds}
      triggerLabel={summary.label}
      triggerDetail={summary.detail}
      sortSelectedFirst
      disabled={disabled}
    />
  )
}

/** 단일 선택 — value/onChange 제어형 */
export function DeviceSelectorSingle({ value, onChange }: {
  value: number | null
  onChange: (id: number | null) => void
}) {
  const { data: devices = [] } = useQuery({
    queryKey: queryKeys.devices,
    queryFn: listDevices,
    staleTime: 5 * 60_000,
  })
  const selectedDevice = devices.find((d) => d.id === value)
  // 기억해 둔 장비가 그 사이 삭제됐으면 선택을 비운다(없는 장비로 조회하지 않도록)
  useEffect(() => {
    if (value != null && devices.length > 0 && !selectedDevice) onChange(null)
  }, [value, devices.length, selectedDevice, onChange])
  return (
    <DeviceDropdownBase
      mode="single"
      selectedIds={value != null ? [value] : []}
      onSelect={(id) => onChange(value === id ? null : id)}
      onClear={() => onChange(null)}
      triggerLabel={selectedDevice ? selectedDevice.name : NO_SELECTION_LABEL}
      triggerDetail={selectedDevice ? `${selectedDevice.name} (${selectedDevice.ip_address})` : undefined}
      showClearInTrigger
    />
  )
}
