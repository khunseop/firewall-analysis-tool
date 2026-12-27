import { Expand } from 'lucide-react'
import type { ColDef } from '@ag-grid-community/core'
import { formatNumber } from '@/lib/utils'
import { makePolicyCols } from './policyColumns'
import { PolicyMultiSelect } from './PolicyMultiSelect'
import type { QuickAnalysisModule, QuickModuleParamsContext } from './types'
import { STATUS_COLOR } from '@/lib/statusColors'

// 출발지·목적지 범위가 IPv4 전체(any, 0.0.0.0/0)면 숫자 대신 'any'로 보여준다 — 정렬·필터는 숫자 그대로
const IPV4_ALL = 2 ** 32
const formatAddressRange = (v: number | null | undefined) => (v === IPV4_ALL ? 'any' : formatNumber(v))

// 판정 사유(백엔드 assess_risk). 판정 기준 도입 전 결과에는 필드가 없다
const flagsOf = (row: Record<string, unknown> | undefined): string[] | null =>
  Array.isArray(row?.risk_flags) ? (row.risk_flags as string[]) : null

export const overPermissiveModule: QuickAnalysisModule = {
  kind: 'quick',
  type: 'over_permissive',
  label: '과허용 정책 분석',
  icon: Expand,
  description: '허용 정책 중 출발지·목적지가 any 또는 /16 이상이거나, 서비스가 1,000포트 이상인 정책을 검토 대상으로 판정합니다.',
  describeParams: (p) => {
    const ids = Array.isArray(p.target_policy_ids) ? p.target_policy_ids : []
    return ids.length > 0 ? `정책 ${ids.length}개 대상` : '전체 정책 대상'
  },
  paramsToValues: (p) => ({ targetPolicyIds: Array.isArray(p.target_policy_ids) ? p.target_policy_ids : [] }),
  renderParams: (ctx: QuickModuleParamsContext) => (
    <div className="space-y-1.5">
      <label className="text-11 font-semibold text-ds-slate">분석 대상 정책 (미선택 시 전체)</label>
      <PolicyMultiSelect
        deviceId={ctx.deviceId}
        value={(ctx.values.targetPolicyIds as number[] | undefined) ?? []}
        onChange={(ids) => ctx.setValue('targetPolicyIds', ids)}
        placeholder="전체 정책 분석"
      />
    </div>
  ),
  buildParams: (ctx) => {
    const targetPolicyIds = (ctx.values.targetPolicyIds as number[] | undefined) ?? []
    return { targetPolicyIds: targetPolicyIds.length > 0 ? targetPolicyIds : undefined }
  },
  columns: (onRuleNameClick): ColDef[] => [
    {
      headerName: '판정', filter: 'agTextColumnFilter', pinned: 'left', width: 230,
      valueGetter: (p) => {
        const flags = flagsOf(p.data)
        if (!flags) return ''
        return flags.length > 0 ? flags.join(', ') : '기준 미만'
      },
      cellStyle: (p) => (flagsOf(p.data)?.length ? { color: STATUS_COLOR.danger, fontWeight: '500' } : null),
    },
    { field: 'source_range_size', headerName: '출발지 범위', filter: 'agNumberColumnFilter', width: 130, valueFormatter: (p) => formatAddressRange(p.value) },
    { field: 'destination_range_size', headerName: '목적지 범위', filter: 'agNumberColumnFilter', width: 130, valueFormatter: (p) => formatAddressRange(p.value) },
    { field: 'service_range_size', headerName: '서비스 범위', filter: 'agNumberColumnFilter', width: 130, valueFormatter: (p) => formatNumber(p.value) },
    ...makePolicyCols(onRuleNameClick),
  ],
  summary: (r) => {
    if (r.length > 0 && flagsOf(r[0]) === null) return `정책 ${formatNumber(r.length)}건 (판정 기준 도입 전 결과 — 다시 실행하면 검토 대상이 표시됩니다)`
    const flagged = r.filter((row) => (flagsOf(row)?.length ?? 0) > 0).length
    return `검토 대상 ${formatNumber(flagged)}건 / 전체 ${formatNumber(r.length)}건`
  },
}
