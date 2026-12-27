import { Copy } from 'lucide-react'
import type { ColDef, RowClassParams } from '@ag-grid-community/core'
import type { QuickAnalysisModule } from './types'
import { STATUS_COLOR } from '@/lib/statusColors'

export const duplicateObjectsModule: QuickAnalysisModule = {
  kind: 'quick',
  type: 'duplicate_objects',
  label: '중복 객체 분석',
  icon: Copy,
  description: '값은 같은데 이름만 다른 주소·서비스 객체와 그룹을 묶어 보여 줍니다.',
  multiDevice: true,
  buildParams: () => ({}),
  columns: (): ColDef[] => [
    { field: 'set_number', headerName: '묶음', filter: 'agNumberColumnFilter', pinned: 'left', width: 80 },
    { field: 'kind', headerName: '종류', filter: 'agTextColumnFilter', pinned: 'left', width: 110 },
    { field: 'name', headerName: '객체명', filter: 'agTextColumnFilter', pinned: 'left', width: 200 },
    { field: 'value', headerName: '값', filter: 'agTextColumnFilter', width: 260 },
    { field: 'policy_refs', headerName: '정책에서 직접 사용', filter: 'agNumberColumnFilter', width: 150, valueFormatter: (p) => `${p.value ?? 0}개` },
    { field: 'same_count', headerName: '같은 값 객체 수', filter: 'agNumberColumnFilter', width: 130 },
    { field: 'description', headerName: '설명', filter: 'agTextColumnFilter', width: 200 },
  ],
  summary: (r) => {
    const sets = new Set(r.map((x) => x['set_number']))
    return `중복 묶음 ${sets.size}개 (객체 ${r.length}개)`
  },
  // 묶음끼리 구분되도록 번갈아 옅게 칠한다
  rowStyle: (p: RowClassParams<Record<string, unknown>>) =>
    p.data && Number(p.data.set_number) % 2 === 0 ? { backgroundColor: STATUS_COLOR.stripeBg } : undefined,
}
