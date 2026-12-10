import { Pencil, RotateCcw } from 'lucide-react'
import type { ColDef } from '@ag-grid-community/core'
import type { Policy } from '@/api/firewall'
import {
  ACTION_TEXT, PENDING_STATUS_META, formatTagList, lastHitClass, lastHitText, parseCSVTokens, tagListTooltip,
  type PendingStatus,
} from './policyCellUtils'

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
    // 글자만 꾸미는 셀은 React 렌더러 대신 cellClass로 — 스크롤 때 셀마다 컴포넌트를 마운트하지 않는다
    cellClass: 'cell-mono font-semibold text-ds-tertiary',
  },
  {
    field: 'seq', headerName: '#', width: 52, suppressSizeToFit: true,
    cellClass: 'cell-mono text-ds-on-surface-variant tabular-nums',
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
          <span title={p.value ?? undefined} className={`min-w-0 font-mono text-xs font-semibold truncate ${p.data?._pendingStatus === 'deleted' ? 'text-ds-on-surface-variant line-through' : ''}`}>{p.value ?? '-'}</span>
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
  // 아래 칸들은 모두 글자 + cellClass — 셀마다 React 컴포넌트를 만들지 않는다
  {
    field: 'action', headerName: '액션', width: 84, suppressSizeToFit: true,
    cellClass: (p) => `uppercase ${ACTION_TEXT[String(p.value ?? '').toLowerCase()] ?? 'font-semibold'}`,
  },
  {
    // 활성은 기본값이라 비워 두고, 비활성만 글자로 — 행 전체는 row-disabled로 흐려진다
    field: 'enable', headerName: '활성', width: 62, suppressSizeToFit: true,
    // boolean 필드는 AG Grid가 체크박스 렌더러를 자동으로 붙이므로 끈다
    cellDataType: false,
    cellClass: 'text-ds-on-surface-muted',
    valueFormatter: (p) => (p.value === false ? '비활성' : ''),
  },
  ...(['source', 'destination', 'service'] as const).map((field): ColDef<Policy> => ({
    field,
    headerName: field === 'source' ? '출발지' : field === 'destination' ? '목적지' : '서비스',
    width: field === 'service' ? 150 : 180,
    minWidth: field === 'service' ? 130 : 160,
    maxWidth: field === 'service' ? 220 : 260,
    editable: isRowEditable,
    cellClass: 'cell-mono',
    valueFormatter: (p) => formatTagList(p.value),
    tooltipValueGetter: (p) => tagListTooltip(p.value),
  })),
  {
    field: 'user', headerName: '사용자', width: 110, minWidth: 100, maxWidth: 160, suppressSizeToFit: true, editable: isRowEditable,
    cellClass: 'cell-mono',
    valueFormatter: (p) => {
      if (!p.value) return '-'
      const users = parseCSVTokens(p.value)
      return users.length > 1 ? `${users[0]} +${users.length - 1}` : users[0]
    },
  },
  { field: 'application', headerName: '애플리케이션', width: 130, suppressSizeToFit: true, hide: !editMode, editable: isRowEditable },
  { field: 'from_zone', headerName: 'from(존)', width: 110, suppressSizeToFit: true, hide: !editMode, editable: isRowEditable },
  { field: 'to_zone', headerName: 'to(존)', width: 110, suppressSizeToFit: true, hide: !editMode, editable: isRowEditable },
  { field: 'log_setting', headerName: 'log-setting', width: 120, suppressSizeToFit: true, hide: !editMode },
  {
    field: 'security_profile', headerName: '보안 프로파일', width: 130, suppressSizeToFit: true,
    cellClass: (p) => (p.value ? '' : 'text-ds-on-surface-muted'),
    valueFormatter: (p) => p.value || '-',
  },
  {
    field: 'category', headerName: '카테고리', width: 100, suppressSizeToFit: true,
    cellClass: 'text-ds-on-surface-variant',
    valueFormatter: (p) => p.value || '-',
  },
  {
    field: 'description', headerName: '설명', flex: 1, minWidth: 120,
    cellClass: '!text-xs text-ds-on-surface-variant',
    valueFormatter: (p) => p.value ?? '-',
  },
  {
    field: 'last_hit_date', headerName: '마지막 사용일', width: 130, minWidth: 120, suppressSizeToFit: true,
    cellClass: (p) => lastHitClass(p.value),
    valueFormatter: (p) => lastHitText(p.value),
  },
  {
    field: 'hit_count', headerName: '히트 횟수', width: 100, suppressSizeToFit: true,
    cellClass: 'text-ds-on-surface-variant tabular-nums',
    valueFormatter: (p) => (p.value == null ? '-' : String(p.value)),
  },
  { field: 'vsys', headerName: 'VSYS', width: 72, hide: true },
]
}
