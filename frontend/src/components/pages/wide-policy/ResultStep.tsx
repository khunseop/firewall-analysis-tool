import { useState } from 'react'
import { toast } from 'sonner'
import { CheckCircle2, Copy, Download, Loader2, XCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { notify } from '@/lib/notify'
import { downloadWidePolicyResult, type WidePolicyResult } from '@/api/widePolicy'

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

export function ResultStep({ projectId, result }: { projectId: number; result: WidePolicyResult }) {
  const [downloading, setDownloading] = useState(false)
  const { missing_count, over, missing_examples } = result.verify
  const ok = missing_count === 0 && over.length === 0

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(result.paste_text)
      toast.success('붙여넣기 텍스트를 복사했습니다.')
    } catch {
      notify('복사 실패', '클립보드에 쓸 수 없습니다. 엑셀 받기를 이용해 주세요.', 'error')
    }
  }

  const download = async () => {
    setDownloading(true)
    try {
      await downloadWidePolicyResult(projectId)
    } catch (e) {
      notify('엑셀 받기 실패', (e as Error).message, 'error')
    } finally {
      setDownloading(false)
    }
  }

  return (
    <div className="space-y-3">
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
        <Button variant="outline" size="sm" onClick={copy} disabled={!result.paste_text}>
          <Copy /> 붙여넣기 텍스트 복사
        </Button>
        <Button variant="outline" size="sm" onClick={download} disabled={downloading}>
          {downloading ? <Loader2 className="animate-spin" /> : <Download />} 엑셀 받기
        </Button>
      </div>
      <p className="text-xs text-ds-on-surface-variant">
        편집모드에서 '새 정책 붙여넣기'에 넣고, 배치 위치를 <span className="font-semibold text-ds-on-surface">{result.scope.rule_name}</span> 바로 위로 지정하세요
      </p>
    </div>
  )
}
