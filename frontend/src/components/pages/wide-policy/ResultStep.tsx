import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Copy, Download, Loader2, XCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { notify } from '@/lib/notify'
import { copyText } from '@/lib/clipboard'
import { queryKeys } from '@/api/queryKeys'
import {
  downloadNgfGroupBatch,
  downloadNgfPolicyBatch,
  downloadNgfPolicyBatchInlineGroups,
  downloadWidePolicyResult,
  getWidePolicyNgfCheck,
  type WidePolicyResult,
} from '@/api/widePolicy'

const ipv4 = (v: unknown) => {
  const x = Number(v)
  if (!Number.isInteger(x) || x < 0 || x > 0xffffffff) return String(v)
  return [x >>> 24, (x >>> 16) & 255, (x >>> 8) & 255, x & 255].join('.')
}

function Check({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span className={`flex items-center gap-1 text-13 font-semibold ${ok ? 'text-status-ok' : 'text-status-danger'}`}>
      {ok ? <CheckCircle2 className="w-4 h-4" aria-hidden="true" /> : <XCircle className="w-4 h-4" aria-hidden="true" />}
      {label}
    </span>
  )
}

function IncrementalSection({ result }: { result: WidePolicyResult }) {
  const inc = result.incremental
  if (!inc) return null
  const n = (v: number) => v.toLocaleString('ko-KR')
  const outOfScope = result.summary.out_of_scope
  return (
    <div className="space-y-2 rounded-lg border border-ds-outline-variant/30 px-3 py-2">
      <p className="text-13 font-semibold text-ds-on-surface">증분 분석 — 기존 분석정책 {inc.existing.length}개 기준</p>
      <p className="text-xs text-ds-on-surface-variant">
        이미 허용 {n(inc.covered)}건 · 기존 정책 수정 {n(inc.modified_flows)}건(정책 {inc.modifications.length}개) ·
        신규 정책 대상 {n(inc.new_flows)}건
      </p>
      {outOfScope > 0 && (
        <p className="flex items-start gap-1.5 text-xs text-status-warn">
          <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
          <span>원 광대역 정책 범위 밖 통신 {n(outOfScope)}건 — 분석정책으로 만들지 않았습니다. 엑셀 '범위 밖·수동 확인' 시트에서 확인하세요.</span>
        </p>
      )}
      {inc.modifications.length > 0 ? (
        <>
          <p className="text-xs font-semibold text-ds-on-surface">기존 정책 수정안 — 서비스·목적지가 같아 출발지만 추가</p>
          <div className="max-h-64 overflow-auto rounded border border-ds-outline-variant/20">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-ds-surface-container-low text-left text-ds-on-surface-variant">
                <tr>
                  <th className="px-2 py-1 font-semibold">정책명</th>
                  <th className="px-2 py-1 font-semibold">추가 출발지</th>
                  <th className="px-2 py-1 font-semibold text-right">통신</th>
                </tr>
              </thead>
              <tbody>
                {inc.modifications.map((m) => (
                  <tr key={m.policy} className="border-t border-ds-outline-variant/20 align-top">
                    <td className="px-2 py-1 text-ds-on-surface">{m.policy}</td>
                    <td className="px-2 py-1 font-mono text-11 text-ds-on-surface break-all">{m.add_sources.join(', ') || '-'}</td>
                    <td className="px-2 py-1 text-right text-ds-on-surface-variant">{n(m.flow_count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Button variant="outline" size="sm" onClick={() => copyText(inc.paste_text)}>
            <Copy /> 수정안 복사
          </Button>
        </>
      ) : (
        <p className="text-xs text-ds-on-surface-variant">수정할 기존 정책이 없습니다.</p>
      )}
      <p className="text-xs text-ds-on-surface-variant">
        아래 검증·붙여넣기 텍스트는 신규 정책 {result.candidates.length}개에 대한 것입니다.
      </p>
    </div>
  )
}

export function ResultStep({ projectId, result }: { projectId: number; result: WidePolicyResult }) {
  const [downloading, setDownloading] = useState<string | null>(null)
  const { missing_count, over, missing_examples } = result.verify
  const ok = missing_count === 0 && over.length === 0
  const ngf = result.ngf
  const [comment, setComment] = useState('')
  // 결과가 바뀌면(재실행) 다시 점검 — 분석정책 이름 목록을 키로 쓴다
  const ngfCheck = useQuery({
    queryKey: queryKeys.widePolicyNgfCheck(projectId, result.candidates.map((c) => c.name).join(',')),
    queryFn: () => getWidePolicyNgfCheck(projectId),
    enabled: !!ngf && !ngf.zone_missing,
  })
  const ngfErrors = ngfCheck.data?.errors ?? []
  const ngfWarnings = ngfCheck.data?.warnings ?? []

  const download = async (key: string, fn: (id: number) => Promise<void>) => {
    setDownloading(key)
    try {
      await fn(projectId)
    } catch (e) {
      notify('엑셀 받기 실패', (e as Error).message, 'error')
    } finally {
      setDownloading(null)
    }
  }
  const icon = (key: string) => (downloading === key ? <Loader2 className="animate-spin" /> : <Download />)

  return (
    <div className="space-y-3">
      <IncrementalSection result={result} />
      <div className="flex items-center gap-4">
        <Check ok={missing_count === 0} label={`누락 ${missing_count.toLocaleString('ko-KR')}건`} />
        <Check ok={over.length === 0} label={`과허용 ${over.length.toLocaleString('ko-KR')}건`} />
      </div>

      {!ok && (
        <div className="space-y-2 rounded-lg border border-status-danger-line bg-status-danger-bg px-3 py-2 text-xs text-status-danger">
          <p className="font-semibold">검증에 실패했습니다. 아래 내용을 확인한 뒤 묶음 설정을 바꿔 다시 계산하세요.</p>
          {missing_count > 0 && (
            <div>
              <p>누락 — 새 정책으로 허용되지 않는 통신{missing_count > missing_examples.length ? ` (앞 ${missing_examples.length}건)` : ''}</p>
              <ul className="mt-0.5 max-h-40 overflow-auto font-mono text-11">
                {missing_examples.map((f, i) => (
                  <li key={i}>
                    {ipv4(f.src_ip)} → {ipv4(f.dst_ip)} {f.protocol}/{f.dst_port}
                    {f.application ? ` ${f.application}` : ''}
                    {f.src_zone || f.dst_zone ? ` (${f.src_zone || '-'} → ${f.dst_zone || '-'})` : ''}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {over.length > 0 && (
            <div>
              <p>과허용 — 기준정책보다 넓게 허용하는 정책</p>
              <ul className="mt-0.5 max-h-40 overflow-auto text-11">
                {over.map(([name, reason], i) => <li key={i}>{name}: {reason}</li>)}
              </ul>
            </div>
          )}
        </div>
      )}

      <div className="flex items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          onClick={() => copyText(result.paste_text)}
          disabled={!result.paste_text || over.length > 0}
        >
          <Copy /> 붙여넣기 텍스트 복사
        </Button>
        <Button variant="outline" size="sm" onClick={() => download('xlsx', downloadWidePolicyResult)} disabled={!!downloading}>
          {icon('xlsx')} 엑셀 받기
        </Button>
        {ngf && (
          <>
            <Button
              variant="outline"
              size="sm"
              onClick={() => download('ngf-policy', (id) => downloadNgfPolicyBatch(id, comment))}
              disabled={!!downloading || ngf.zone_missing || over.length > 0 || ngfErrors.length > 0}
            >
              {icon('ngf-policy')} NGF 정책 배치파일
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => download('ngf-group', downloadNgfGroupBatch)}
              disabled={!!downloading || ngf.zone_missing || over.length > 0 || ngfErrors.length > 0 || ngf.group_count === 0}
            >
              {icon('ngf-group')} NGF 그룹 배치파일
            </Button>
            {ngf.group_count > 0 && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => download('ngf-inline', (id) => downloadNgfPolicyBatchInlineGroups(id, comment))}
                disabled={!!downloading || ngf.zone_missing || over.length > 0 || ngfErrors.length > 0}
              >
                {icon('ngf-inline')} NGF 정책 배치파일(그룹 포함)
              </Button>
            )}
          </>
        )}
        {over.length > 0 && <span className="text-xs text-status-danger">과허용 검증 실패 — 복사할 수 없습니다</span>}
      </div>
      {ngf && (
        <label className="flex items-center gap-2 text-xs text-ds-on-surface-variant">
          NGF 정책 Comment
          <Input
            className="w-80"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="비우면 빈칸 — 모든 분석정책에 같은 값"
          />
        </label>
      )}
      {ngf && (
        <div className="space-y-0.5 text-xs text-ds-on-surface-variant">
          {ngf.zone_missing ? (
            <p className="text-status-danger">기준정책 존이 비어 있어 NGF 배치파일을 받을 수 없습니다. 장비를 다시 동기화한 뒤 분석을 다시 실행하세요.</p>
          ) : (
            <p>
              NGF: 그룹 배치파일을 먼저 올린 뒤 정책 배치파일을 올리세요. '그룹 포함'은 그룹 배치파일 없이 정책 배치파일 한 번으로 그룹까지 만들 때 씁니다.{' '}
              {ngf.group_count > 0 ? `그룹객체 ${ngf.group_count}개 (출발지·목적지가 60개를 넘는 쪽)` : '그룹객체가 필요한 정책이 없습니다 (모두 60개 이하).'}
            </p>
          )}
          {ngfErrors.length > 0 && (
            <p className="text-status-danger">NGF 배치파일을 만들 수 없습니다: {ngfErrors.slice(0, 5).join(' / ')}</p>
          )}
          {ngfWarnings.length > 0 && (
            <p className="text-status-draft">기존 객체 이름 충돌 {ngfWarnings.length}건: {ngfWarnings.slice(0, 5).join(' / ')}{ngfWarnings.length > 5 ? ' …' : ''}</p>
          )}
          {ngf.service_over.length > 0 && (
            <p className="text-status-danger">서비스가 60개를 넘는 정책: {ngf.service_over.join(', ')} — 업로드 전에 확인하세요</p>
          )}
        </div>
      )}
      {!ngf && <p className="text-xs text-ds-on-surface-variant">
        편집모드에서 '새 정책 붙여넣기'에 넣고, 배치 위치를 <span className="font-semibold text-ds-on-surface">{result.scope.rule_name}</span> 바로 위로 지정하세요
      </p>}
    </div>
  )
}
