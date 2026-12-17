import { Info, Loader2, RefreshCcw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import type { WidePolicyCandidate, WidePolicyResult } from '@/api/widePolicy'

/** 입력 중인 한도 값 — 숫자 칸은 문자열로 들고 있다가 부모가 범위를 확인한다 */
export interface LimitsDraft { max_objects: string; max_split: string; auto_widen: boolean; max_services: string; class_c: boolean }

interface Props {
  result: WidePolicyResult
  /** 기준정책의 rule 순번 — 모르면 null */
  baseSeq: number | null
  limits: LimitsDraft
  onLimitsChange: (limits: LimitsDraft) => void
  dirty: boolean
  recalcBlockReason: string | null
  starting: boolean
  onRecalc: () => void
}

const n = (v: number) => v.toLocaleString('ko-KR')
/** 기존 광대역 정책 대비 비율(0~1)을 퍼센트로. 1% 미만은 유효숫자 2자리까지 (엑셀 결과 요약과 같은 규칙) */
const pct = (ratio: number | null | undefined) => {
  if (ratio == null) return '-'
  const v = ratio * 100
  if (v <= 0) return '0%'
  if (v >= 1) return `${v.toFixed(2)}%`
  const digits = Math.min(-Math.floor(Math.log10(v)) + 1, 12)
  const text = v.toFixed(digits)
  return Number(text) > 0 ? `${text}%` : '0.000000000001% 미만'
}

function WidenSwitch({ checked, label, onChange }: { checked: boolean; label: string; onChange: (v: boolean) => void }) {
  return (
    <button
      type="button" role="switch" aria-checked={checked} aria-label={label}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative h-5 w-9 shrink-0 rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40',
        checked ? 'bg-ds-tertiary' : 'bg-ds-outline-variant',
      )}
    >
      <span className={cn('absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform', checked && 'translate-x-4')} />
    </button>
  )
}

const stageLabel = (c: WidePolicyCandidate) =>
  (c.prefix ?? 24) >= 32 ? '단일 IP' : (c.prefix ?? 24) === 24 ? '최대 /24' : `최대 /${c.prefix} 넓힘`

const rangeOk = (v: string, lo: number, hi: number) => /^\d+$/.test(v.trim()) && Number(v) >= lo && Number(v) <= hi

export function GroupReview({ result, baseSeq, limits, onLimitsChange, dirty, recalcBlockReason, starting, onRecalc }: Props) {
  const s = result.summary
  const period = s.time_min ? `${s.time_min.slice(0, 10)}~${(s.time_max ?? s.time_min).slice(0, 10)}` : null

  return (
    <div className="space-y-3">
      <div className="space-y-1 text-13 text-ds-on-surface">
        <p>
          요약: 원본 {n(s.total_rows)}줄 → 고유 통신 {n(s.unique_flows)} · 범위 밖 {n(s.out_of_scope)} · 정책 {n(s.policy_count)}개 ·
          객체 {n(s.object_count_before)} → {n(s.object_count_after)}
          {s.coverage && (
            <span title="기존 광대역 정책이 여는 범위를 100%로 볼 때 분석정책이 여는 비율. 쌍은 정책마다 (출발지 IP 수 × 목적지 IP 수)의 합이며 포트는 빼고 셉니다. 최대 분할을 늘리면 보통 줄어듭니다.">
              {' '}· 기존 대비 열리는 범위 <span className="font-semibold">{pct(s.coverage.pairs)}</span>
              {` (출발지 ${pct(s.coverage.src)}, 목적지 ${pct(s.coverage.dst)})`}
            </span>
          )}
        </p>
        <p className="text-xs text-ds-on-surface-variant">
          기준정책: <span className="font-semibold text-ds-on-surface">{result.scope.rule_name}</span>
          {baseSeq !== null && ` (rule 순번 ${baseSeq})`}
          {period && ` · 로그 시간 ${period}`}
          {s.bad_rows > 0 && ` · 읽지 못한 줄 ${n(s.bad_rows)}`}
          {(s.ftp_data_excluded ?? 0) > 0 && ` · FTP 데이터 통신 제외 ${n(s.ftp_data_excluded ?? 0)}`}
          {(s.ftp_data_guessed ?? 0) > 0 && ` · FTP 데이터 추정 제외 ${n(s.ftp_data_guessed ?? 0)}`}
          {s.other_protocol > 0 && ` · TCP/UDP 외 통신 ${n(s.other_protocol)}`}
        </p>
      </div>

      <div className="flex flex-wrap items-start gap-x-6 gap-y-2">
        <label className="space-y-1">
          <span className="block text-xs text-ds-on-surface-variant">정책당 객체 한도</span>
          <Input
            type="number" min={2} max={100000} step={1} inputMode="numeric" className="w-28"
            value={limits.max_objects}
            aria-invalid={!rangeOk(limits.max_objects, 2, 100000)}
            onChange={(e) => onLimitsChange({ ...limits, max_objects: e.target.value })}
          />
          {!rangeOk(limits.max_objects, 2, 100000) && <span className="block text-xs text-status-warn">2~100000 사이 정수</span>}
        </label>
        <label className="space-y-1">
          <span className="block text-xs text-ds-on-surface-variant">최대 분할</span>
          <Input
            type="number" min={1} max={20} step={1} inputMode="numeric" className="w-24"
            value={limits.max_split}
            aria-invalid={!rangeOk(limits.max_split, 1, 20)}
            onChange={(e) => onLimitsChange({ ...limits, max_split: e.target.value })}
          />
          {!rangeOk(limits.max_split, 1, 20) && <span className="block text-xs text-status-warn">1~20 사이 정수</span>}
        </label>
        <label className="space-y-1">
          <span className="block text-xs text-ds-on-surface-variant">정책당 서비스 한도</span>
          <Input
            type="number" min={1} max={1000} step={1} inputMode="numeric" className="w-24"
            value={limits.max_services}
            aria-invalid={!rangeOk(limits.max_services, 1, 1000)}
            onChange={(e) => onLimitsChange({ ...limits, max_services: e.target.value })}
          />
          {!rangeOk(limits.max_services, 1, 1000) && <span className="block text-xs text-status-warn">1~1000 사이 정수</span>}
        </label>
        <div className="space-y-1" title="로그 IP 대신 /24 단위로 엽니다. 원 정책 범위로 잘라서, 원 정책이 단일 IP면 단일 IP 그대로">
          <span className="block text-xs text-ds-on-surface-variant">C클래스(/24) 단위</span>
          <div className="flex h-8 items-center">
            <WidenSwitch
              checked={limits.class_c} label="C클래스(/24) 단위"
              onChange={(class_c) => onLimitsChange({ ...limits, class_c })}
            />
          </div>
        </div>
        <div className="space-y-1">
          <span className="block text-xs text-ds-on-surface-variant">필요하면 더 넓게</span>
          <div className="flex h-8 items-center">
            <WidenSwitch
              checked={limits.auto_widen} label="필요하면 더 넓게"
              onChange={(auto_widen) => onLimitsChange({ ...limits, auto_widen })}
            />
          </div>
        </div>
      </div>

      {result.candidates.length === 0 ? (
        <p className="text-13 text-ds-on-surface-variant">범위 안 통신이 없어 만들 정책이 없습니다.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-ds-outline-variant/30">
          <table className="w-full text-13">
            <thead className="bg-ds-surface-container-low text-xs text-ds-on-surface-variant">
              <tr>
                <th className="px-3 py-2 text-left font-semibold">분석정책명</th>
                <th className="px-3 py-2 text-left font-semibold">서비스구분</th>
                <th className="px-3 py-2 text-left font-semibold">존</th>
                <th className="px-3 py-2 text-right font-semibold">통신 수</th>
                <th className="px-3 py-2 text-right font-semibold">출발지 전→후</th>
                <th className="px-3 py-2 text-right font-semibold">목적지 전→후</th>
                <th className="px-3 py-2 text-right font-semibold" title="기존 광대역 정책 대비 이 정책이 여는 출발지×목적지 쌍 비율(포트 제외)">기존 대비</th>
                <th className="px-3 py-2 text-left font-semibold" title="주소를 어느 단계까지 묶었는지">축약</th>
                <th className="px-3 py-2 text-left font-semibold" title="객체 한도에 맞춰 정책을 나눈 번호">분할</th>
              </tr>
            </thead>
            <tbody>
              {result.candidates.map((c) => {
                const zone = c.from_zone || c.to_zone ? `${c.from_zone || 'any'} → ${c.to_zone || 'any'}` : '-'
                return (
                  <tr key={c.name} className="border-t border-ds-outline-variant/20">
                    <td className="px-3 py-1.5 break-all">{c.name}</td>
                    <td className="px-3 py-1.5">{c.group}</td>
                    <td className="px-3 py-1.5 text-xs">{zone}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{n(c.flow_count)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{n(c.src_before)} → {n(c.sources.length)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{n(c.dst_before)} → {n(c.destinations.length)}</td>
                    <td className="px-3 py-1.5 text-right tabular-nums">{pct(c.coverage)}</td>
                    <td className="px-3 py-1.5">
                      {stageLabel(c)}
                      {(c.over_limit ?? false) && <span className="ml-2 text-xs text-status-warn">객체 한도 초과</span>}
                      {(c.services_widened ?? false) && <span className="ml-2 text-xs text-status-warn">서비스 넓힘</span>}
                    </td>
                    <td className="px-3 py-1.5 tabular-nums">{(c.parts ?? 1) > 1 ? `${c.part ?? 1}/${c.parts}` : '-'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="flex items-center justify-end gap-2">
        {dirty && (
          <span className="flex items-center gap-1 text-xs text-status-warn">
            <Info className="w-3.5 h-3.5" aria-hidden="true" /> 설정이 바뀌었습니다 — 다시 계산하세요
          </span>
        )}
        {recalcBlockReason && <span className="text-xs text-ds-on-surface-variant">{recalcBlockReason}</span>}
        <Button variant={dirty ? 'gradient' : 'outline'} size="sm" onClick={onRecalc} disabled={!!recalcBlockReason || starting}>
          {starting ? <Loader2 className="animate-spin" /> : <RefreshCcw />}
          다시 계산
        </Button>
      </div>
    </div>
  )
}
