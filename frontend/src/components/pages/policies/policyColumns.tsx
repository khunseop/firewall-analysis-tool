import { Pencil, RotateCcw } from 'lucide-react'
import type { ColDef } from '@ag-grid-community/core'
import type { Policy } from '@/api/firewall'
import { InlineTagCell, LastHitCell } from './policyCells'
import { ACTION_BADGE, PENDING_STATUS_META, parseCSVTokens, type PendingStatus } from './policyCellUtils'

export interface EditablePolicyRow extends Policy {
  _pendingStatus?: PendingStatus
}

/** 정책 그리드 컬럼 정의 — 편집모드 여부에 따라 편집 가능 컬럼·행 액션 버튼이 달라진다. */
export function buildPolicyColumnDefs({
  deviceNameMap, editMode, isRowEditable, onShowDetail, onRevertRow,
}: {
  deviceNameMap: Map<number, string>
  editMode: boolean
  isRowEditable: (params: { data?: EditablePolicyRow }) => boolean
  onShowDetail: (row: EditablePolicyRow) => void
  onRevertRow: (policyId: number) => void
}): ColDef<Policy>[] {
  return [
  {
    headerName: '장비명',
    width: 120,
    suppressSizeToFit: true,
    pinned: 'left',
    valueGetter: (p) => deviceNameMap.get(p.data?.device_id ?? -1) ?? String(p.data?.device_id ?? '-'),
    cellRenderer: (p: { value: string }) => (
      <span className="text-11 font-semibold text-ds-tertiary font-mono">{p.value}</span>
    ),
  },
  {
    field: 'seq', headerName: '#', width: 52, suppressSizeToFit: true,
    cellRenderer: (p: { value: number }) => (
      <span className="font-mono text-xs text-ds-on-surface-variant tabular-nums">{p.value}</span>
    ),
  },
  {
    field: 'rule_name', headerName: '정책명', width: 220, maxWidth: 260, suppressSizeToFit: true,
    cellRenderer: (p: { value: string; data: EditablePolicyRow }) => {
      return (
        <div className="group/row flex items-center gap-1.5 w-full min-w-0">
          {editMode && p.data?._pendingStatus && (
            <span className={`shrink-0 px-1 rounded text-11 font-bold ${PENDING_STATUS_META[p.data._pendingStatus].badge}`}>
              {PENDING_STATUS_META[p.data._pendingStatus].label}
            </span>
          )}
          <span title={p.value ?? undefined} className={`min-w-0 font-mono text-xs font-semibold truncate ${p.data?._pendingStatus === 'deleted' ? 'text-ds-on-surface-variant line-through' : 'text-ds-on-surface'}`}>{p.value ?? '-'}</span>
          {editMode && (
            <button
              type="button"
              title="상세보기(필드 편집)"
              aria-label={`${p.value ?? '정책'} 상세보기·필드 편집`}
              onClick={(e) => { e.stopPropagation(); onShowDetail(p.data) }}
              className="shrink-0 p-1 -m-1 text-ds-on-surface-variant hover:text-ds-tertiary transition-all opacity-0 group-hover/row:opacity-100 focus-visible:opacity-100 [.ag-row-selected_&]:opacity-100"
            >
              <Pencil className="w-3.5 h-3.5" />
            </button>
          )}
          {editMode && p.data?._pendingStatus && p.data.id > 0 && (
            <button
              type="button"
              title="이 정책의 변경 취소"
              aria-label={`${p.value ?? '정책'}의 변경 취소`}
              onClick={(e) => { e.stopPropagation(); onRevertRow(p.data.id) }}
              className="shrink-0 p-1 -m-1 text-ds-on-surface-variant hover:text-ds-error transition-colors"
            >
              <RotateCcw className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      )
    },
  },
  {
    field: 'action', headerName: '액션', width: 72, suppressSizeToFit: true,
    cellRenderer: (p: { value: string }) => {
      const cls = ACTION_BADGE[p.value?.toLowerCase()] ?? 'bg-ds-surface-container text-ds-on-surface-variant'
      return <span className={`inline-flex items-center px-2 py-0.5 rounded text-11 font-bold uppercase ${cls}`}>{p.value}</span>
    },
  },
  {
    field: 'enable', headerName: '활성', width: 62, suppressSizeToFit: true,
    cellRenderer: (p: { value: boolean }) => (
      <span className={`inline-flex items-center px-2 py-0.5 rounded text-11 font-bold ${p.value ? 'bg-green-100 text-green-700' : 'bg-ds-surface-container text-ds-on-surface-variant'}`}>
        {p.value ? '활성' : '비활성'}
      </span>
    ),
  },
  { field: 'source',      headerName: '출발지', width: 180, minWidth: 160, maxWidth: 260, editable: isRowEditable, cellRenderer: (p: { value: string }) => <InlineTagCell value={p.value} /> },
  { field: 'destination', headerName: '목적지', width: 180, minWidth: 160, maxWidth: 260, editable: isRowEditable, cellRenderer: (p: { value: string }) => <InlineTagCell value={p.value} /> },
  { field: 'service',     headerName: '서비스', width: 150, minWidth: 130, maxWidth: 220, editable: isRowEditable, cellRenderer: (p: { value: string }) => <InlineTagCell value={p.value} /> },
  {
    field: 'user', headerName: '사용자', width: 110, minWidth: 100, maxWidth: 160, suppressSizeToFit: true, editable: isRowEditable,
    cellRenderer: (p: { value: string | null }) => {
      if (!p.value) return <span className="text-11 text-ds-on-surface-variant">-</span>
      const users = parseCSVTokens(p.value)
      const first = users[0]
      const extra = users.length - 1
      return (
        <span className="font-mono text-xs text-ds-on-surface">
          {first}{extra > 0 && <span className="text-ds-on-surface-variant"> +{extra}</span>}
        </span>
      )
    },
  },
  { field: 'application', headerName: '애플리케이션', width: 130, suppressSizeToFit: true, hide: !editMode, editable: isRowEditable },
  { field: 'from_zone', headerName: 'from(존)', width: 110, suppressSizeToFit: true, hide: !editMode, editable: isRowEditable },
  { field: 'to_zone', headerName: 'to(존)', width: 110, suppressSizeToFit: true, hide: !editMode, editable: isRowEditable },
  { field: 'log_setting', headerName: 'log-setting', width: 120, suppressSizeToFit: true, hide: !editMode },
  {
    field: 'security_profile', headerName: '보안 프로파일', width: 130, suppressSizeToFit: true,
    cellRenderer: (p: { value: string | null }) =>
      p.value ? <span className="inline-flex items-center px-1.5 py-0.5 rounded text-11 font-semibold bg-purple-100 text-purple-700">{p.value}</span> : <span className="text-11 text-ds-on-surface-variant">-</span>,
  },
  {
    field: 'category', headerName: '카테고리', width: 100, suppressSizeToFit: true,
    cellRenderer: (p: { value: string | null }) =>
      p.value ? <span className="text-11 text-ds-on-surface-variant">{p.value}</span> : <span className="text-11 text-ds-on-surface-variant">-</span>,
  },
  {
    field: 'description', headerName: '설명', flex: 1, minWidth: 120,
    cellRenderer: (p: { value: string | null }) => (
      <span className="text-xs text-ds-on-surface-variant">{p.value ?? '-'}</span>
    ),
  },
  {
    field: 'last_hit_date', headerName: '마지막 사용일', width: 130, minWidth: 120, suppressSizeToFit: true,
    cellRenderer: (p: { value: string | null }) => <LastHitCell value={p.value} />,
  },
  {
    field: 'hit_count', headerName: '히트 횟수', width: 100, suppressSizeToFit: true,
    cellRenderer: (p: { value: number | null }) => (
      <span className="text-11 text-ds-on-surface-variant tabular-nums">{p.value ?? '-'}</span>
    ),
  },
  { field: 'vsys', headerName: 'VSYS', width: 72, hide: true },
]
}
