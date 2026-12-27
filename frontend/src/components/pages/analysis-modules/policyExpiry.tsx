import { CalendarClock } from 'lucide-react'
import type { ColDef, RowClassParams } from '@ag-grid-community/core'
import { makePolicyCols } from './policyColumns'
import type { QuickAnalysisModule, QuickModuleParamsContext } from './types'
import { STATUS_COLOR } from '@/lib/statusColors'

export const policyExpiryModule: QuickAnalysisModule = {
  kind: 'quick',
  type: 'policy_expiry',
  label: '만료 정책 분석',
  icon: CalendarClock,
  description: '정책 설명에 적힌 만료일이 지났거나 곧 지나는 임시 정책을 찾습니다.',
  multiDevice: true,
  describeParams: (p) => (p.days != null ? `${p.days}일 안에 만료` : null),
  paramsToValues: (p) => ({ days: String(p.days ?? '30') }),
  renderParams: (ctx: QuickModuleParamsContext) => (
    <div className="space-y-1.5">
      <label className="text-11 font-semibold text-ds-slate">곧 만료 기준 (일)</label>
      <input
        type="number" min="0"
        value={String(ctx.values.days ?? '30')}
        onChange={(e) => ctx.setValue('days', e.target.value)}
        className="w-32 h-8 px-2.5 text-13 bg-ds-surface-container-low border border-ds-outline-variant/30 rounded-lg focus:outline-none focus:border-ds-tertiary"
      />
      <p className="text-11 text-ds-on-surface-muted">
        이미 지난 정책과 이 일수 안에 지나는 정책을 보여 줍니다. 만료일은 삭제 워크플로우 설정의 신청 정보 규칙으로 먼저 읽고,
        안 맞으면 설명의 기간(<span className="font-mono">2024-01-01~2024-12-31</span>), <span className="font-mono">~날짜</span>, <span className="font-mono">날짜까지</span>, <span className="font-mono">만료: 날짜</span> 표기에서 읽습니다.
      </p>
    </div>
  ),
  buildParams: (ctx) => ({ days: Number(ctx.values.days ?? '30') }),
  validate: (ctx) => (Number(ctx.values.days ?? '30') < 0 ? '기준 일수는 0 이상이어야 합니다.' : null),
  columns: (onRuleNameClick): ColDef[] => [
    { field: 'status', headerName: '상태', filter: 'agTextColumnFilter', pinned: 'left', width: 120 },
    { field: 'end_date', headerName: '만료일', filter: 'agTextColumnFilter', pinned: 'left', width: 110 },
    { field: 'days_left', headerName: '남은 일수', filter: 'agNumberColumnFilter', width: 100 },
    { field: 'date_source', headerName: '만료일 근거', filter: 'agTextColumnFilter', width: 110 },
    ...makePolicyCols(onRuleNameClick),
  ],
  summary: (r) => {
    const expired = r.filter((x) => Number(x['days_left']) < 0).length
    return `만료 정책 ${r.length}건 (이미 만료 ${expired}건 / 곧 만료 ${r.length - expired}건)`
  },
  rowStyle: (p: RowClassParams<Record<string, unknown>>) =>
    p.data && Number(p.data.days_left) < 0 ? { backgroundColor: STATUS_COLOR.dangerBg } : undefined,
}
