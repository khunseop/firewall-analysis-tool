import { useRef, useCallback, useMemo, useEffect, forwardRef, useImperativeHandle } from 'react'
import { AgGridReact } from '@ag-grid-community/react'
import {
  ModuleRegistry,
  type ColDef, type GridApi, type GridReadyEvent,
  type RowClassParams, type RowClassRules, type SelectionColumnDef, type RowStyle, type RowClickedEvent,
  type IRowNode, type CellValueChangedEvent, type FilterChangedEvent,
} from '@ag-grid-community/core'
import { ClientSideRowModelModule } from '@ag-grid-community/client-side-row-model'
import { CsvExportModule } from '@ag-grid-community/csv-export'
import { LoadingOverlay } from '@/components/shared/LoadingOverlay'

import '@ag-grid-community/styles/ag-grid.css'
import '@ag-grid-community/styles/ag-theme-quartz.css'

ModuleRegistry.registerModules([ClientSideRowModelModule, CsvExportModule])

export interface AgGridWrapperHandle {
  gridApi: GridApi | null
}

interface AgGridWrapperProps<T> {
  columnDefs: ColDef<T>[]
  rowData: T[]
  getRowId?: (params: { data: T }) => string
  onGridReady?: (params: GridReadyEvent<T>) => void
  getRowStyle?: (params: RowClassParams<T>) => RowStyle | undefined
  /** 행 클래스 규칙 — 렌더마다 재평가되지 않도록 모듈 상수로 넘길 것 */
  rowClassRules?: RowClassRules<T>
  quickFilterText?: string
  height?: string | number
  domLayout?: 'normal' | 'autoHeight' | 'print'
  noRowsText?: string
  /** true인 동안 그리드 위에 중앙 로딩 오버레이를 표시 (그리드는 마운트 상태 유지) */
  loading?: boolean
  loadingLabel?: string
  defaultColDefOverride?: Record<string, unknown>
  onRowClicked?: (event: RowClickedEvent<T>) => void
  /** 컬럼을 컨테이너 너비에 맞게 분배 (기본값: false = 내용 기반 자동 너비) */
  fitColumns?: boolean
  rowHeight?: number
  rowSelection?: 'single' | 'multiple' | {
    mode: 'singleRow' | 'multiRow'
    checkboxes?: boolean
    headerCheckbox?: boolean
    selectAll?: 'all' | 'filtered' | 'currentPage'
    enableClickSelection?: boolean
  }
  onSelectionChanged?: (rows: T[]) => void
  /** 체크박스 선택 열 설정(예: 열고정) — 모듈 상수로 넘길 것 */
  selectionColumnDef?: SelectionColumnDef
  /** 컬럼 필터·퀵 필터·외부 필터가 적용될 때마다 호출됨 */
  onFilterChanged?: (event: FilterChangedEvent<T>) => void
  context?: Record<string, unknown>
  isExternalFilterPresent?: () => boolean
  doesExternalFilterPass?: (node: IRowNode<T>) => boolean
  /** 컬럼에 editable:true를 설정했을 때, 셀 편집이 커밋되면 호출됨 */
  onCellValueChanged?: (event: CellValueChangedEvent<T>) => void
  /** true면 rowData 참조가 바뀌어도 autoSizeAllColumns를 재실행하지 않음 — 대량 데이터를 자주(예: 셀 편집마다) 갱신하는 화면에서 전체 컬럼 재계산 비용을 피하기 위함 */
  skipAutoSizeOnDataChange?: boolean
  /** true면 행이 적을 때 표 높이를 행 수에 맞게 줄인다(height가 최대치) — 몇 줄짜리 표 아래로 빈 칸이 길게 남지 않도록 */
  shrinkToRows?: boolean
}

const HEADER_HEIGHT = 32
/** 행이 없을 때 빈 상태 안내가 들어갈 최소 높이 */
const EMPTY_MIN_HEIGHT = 220

function AgGridWrapperInner<T>(
  {
    columnDefs,
    rowData,
    getRowId,
    onGridReady,
    getRowStyle,
    rowClassRules,
    quickFilterText,
    height = 'calc(100vh - 200px)',
    domLayout,
    noRowsText = '데이터가 없습니다.',
    loading = false,
    loadingLabel,
    defaultColDefOverride,
    onRowClicked,
    fitColumns = false,
    rowHeight,
    rowSelection,
    onSelectionChanged,
    selectionColumnDef,
    onFilterChanged,
    context,
    isExternalFilterPresent,
    doesExternalFilterPass,
    onCellValueChanged,
    skipAutoSizeOnDataChange = false,
    shrinkToRows = false,
  }: AgGridWrapperProps<T>,
  ref: React.ForwardedRef<AgGridWrapperHandle>
) {
  const gridApiRef = useRef<GridApi<T> | null>(null)

  useImperativeHandle(ref, () => ({
    get gridApi() {
      return gridApiRef.current
    },
  }))

  const handleGridReady = useCallback(
    (params: GridReadyEvent<T>) => {
      gridApiRef.current = params.api
      onGridReady?.(params)
    },
    [onGridReady]
  )

  const handleFirstDataRendered = useCallback(() => {
    if (fitColumns) {
      gridApiRef.current?.sizeColumnsToFit()
    } else {
      gridApiRef.current?.autoSizeAllColumns(false)
    }
  }, [fitColumns])

  // rowData가 실제로 교체될 때(새 검색 결과)만 autoSize — 타이핑·필터링 시 불필요한 리사이즈 방지
  useEffect(() => {
    if (skipAutoSizeOnDataChange || rowData.length === 0) return
    const id = requestAnimationFrame(() => {
      if (fitColumns) {
        gridApiRef.current?.sizeColumnsToFit()
      } else {
        gridApiRef.current?.autoSizeAllColumns(false)
      }
    })
    return () => cancelAnimationFrame(id)
  }, [rowData]) // eslint-disable-line react-hooks/exhaustive-deps

  // 빈 상태 문구가 바뀌어도(예: 검색 전 → 검색 후 → 편집모드) 이미 떠 있는 오버레이는 갱신되지 않으므로 다시 띄운다
  useEffect(() => {
    const api = gridApiRef.current
    if (!api || loading || api.getDisplayedRowCount() > 0) return
    const id = requestAnimationFrame(() => api.showNoRowsOverlay())
    return () => cancelAnimationFrame(id)
  }, [noRowsText]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleGridSizeChanged = useCallback(() => {
    if (fitColumns) {
      gridApiRef.current?.sizeColumnsToFit()
    }
  }, [fitColumns])

  const handleSelectionChanged = useCallback(
    (e: { api: GridApi<T> }) => onSelectionChanged?.(e.api.getSelectedRows()),
    [onSelectionChanged]
  )

  const defaultColDef = useMemo(() => ({
    resizable: true,
    filter: true,
    sortable: true,
    filterParams: { buttons: ['reset', 'apply'] },
    ...defaultColDefOverride,
  }), [defaultColDefOverride])

  const containerClass = `ag-theme-quartz w-full relative${onRowClicked ? ' ag-clickable-rows' : ''}`
  const isFill = height === '100%'
  const isAutoHeight = domLayout === 'autoHeight'
  const maxHeight = typeof height === 'number' ? `${height}px` : height
  // 가로 스크롤바가 생겨도 마지막 행이 가리지 않도록 약간 여유를 둔다
  const fitted = rowData.length === 0 ? EMPTY_MIN_HEIGHT : HEADER_HEIGHT + rowData.length * (rowHeight ?? 28) + 14
  const boxHeight = shrinkToRows && !isFill ? `min(${maxHeight}, ${fitted}px)` : height

  return (
    <div
      className={isFill ? `${containerClass} flex-1 min-h-0` : containerClass}
      style={isFill || isAutoHeight ? undefined : { height: boxHeight }}
    >
      <AgGridReact<T>
        domLayout={domLayout}
        columnDefs={columnDefs}
        rowData={rowData}
        getRowId={getRowId}
        rowHeight={rowHeight ?? 28}
        headerHeight={HEADER_HEIGHT}
        onGridReady={handleGridReady}
        onFirstDataRendered={handleFirstDataRendered}
        onGridSizeChanged={handleGridSizeChanged}
        getRowStyle={getRowStyle}
        rowClassRules={rowClassRules}
        quickFilterText={quickFilterText}
        onRowClicked={onRowClicked}
        rowSelection={rowSelection}
        selectionColumnDef={selectionColumnDef}
        onSelectionChanged={onSelectionChanged ? handleSelectionChanged : undefined}
        onFilterChanged={onFilterChanged}
        context={context}
        isExternalFilterPresent={isExternalFilterPresent}
        doesExternalFilterPass={doesExternalFilterPass}
        onCellValueChanged={onCellValueChanged}
        defaultColDef={defaultColDef}
        enableCellTextSelection
        // 수만 행 정렬·필터 때 행 이동 애니메이션은 비용만 크고 위치 추적을 방해한다
        animateRows={false}
        overlayNoRowsTemplate={`
          <div class="flex flex-col items-center gap-3">
            <div class="p-3 bg-ds-surface-container rounded-full">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="text-ds-on-surface-muted"><path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/></svg>
            </div>
            <span class="text-ds-on-surface-variant font-medium text-sm">${noRowsText}</span>
          </div>
        `}
        overlayLoadingTemplate={`
          <div class="flex flex-col items-center gap-3">
            <svg class="animate-spin h-8 w-8 text-ds-tertiary" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
              <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="3"></circle>
              <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
            </svg>
            <span class="text-ds-on-surface-variant font-semibold text-sm">데이터 분석 중…</span>
          </div>
        `}
      />
      <LoadingOverlay show={loading} label={loadingLabel} />
    </div>
  )
}

export const AgGridWrapper = forwardRef(AgGridWrapperInner) as <T>(
  props: AgGridWrapperProps<T> & { ref?: React.ForwardedRef<AgGridWrapperHandle> }
) => React.ReactElement
