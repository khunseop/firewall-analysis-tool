import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, Download, Loader2, XCircle } from 'lucide-react'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { notify } from '@/lib/notify'
import { queryKeys } from '@/api/queryKeys'
import { downloadNgfBatchPolicies, downloadNgfBatchWorklist, ngfBatchCheck } from '@/api/policyBuilder'

/** SECUI NGF 변경 계획 → 새 정책 배치파일(그룹 포함 형식) + 장비에서 손으로 할 작업 목록 */
export function NgfBatchDialog({ deviceId, signature, onlyMine, onClose }: {
  deviceId: number
  /** 변경 계획이 바뀌면 다시 점검하도록 쿼리키에 넣는 값 */
  signature: string
  onlyMine: boolean
  onClose: () => void
}) {
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState<'policies' | 'worklist' | null>(null)
  const check = useQuery({
    queryKey: queryKeys.policyBuilderNgfCheck(deviceId, signature, onlyMine),
    queryFn: () => ngfBatchCheck(deviceId, onlyMine),
  })
  const data = check.data

  const run = async (key: 'policies' | 'worklist', fn: () => Promise<void>) => {
    setBusy(key)
    try {
      await fn()
    } catch (e) {
      notify('배치파일 받기 실패', (e as Error).message, 'error')
    } finally {
      setBusy(null)
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-2xl bg-ds-surface-container-lowest">
        <DialogHeader>
          <DialogTitle className="font-headline text-ds-on-surface">NGF 배치파일 받기</DialogTitle>
        </DialogHeader>
        {check.isLoading && <p className="flex items-center gap-1.5 text-13 text-ds-on-surface-variant"><Loader2 className="w-4 h-4 animate-spin" /> 점검 중…</p>}
        {check.isError && <p className="text-13 text-status-danger">점검하지 못했습니다: {(check.error as Error).message}</p>}
        {data && (
          <div className="space-y-3 text-13">
            <p className="text-ds-on-surface-variant">
              새 정책 <span className="font-semibold text-ds-on-surface">{data.create_count}건</span>은 정책 배치파일로,
              위치 지정·수정·비활성화·삭제·이동 <span className="font-semibold text-ds-on-surface">{data.manual_count}건</span>은 작업 목록으로 받습니다.
              작업 목록은 장비 화면에서 직접 처리하세요.
            </p>
            {data.errors.length > 0 && (
              <div className="rounded-lg border border-status-danger-line bg-status-danger-bg px-3 py-2 text-xs text-status-danger">
                <p className="flex items-center gap-1 font-semibold"><XCircle className="w-3.5 h-3.5" /> 고쳐야 정책 배치파일을 받을 수 있습니다</p>
                <ul className="mt-1 max-h-40 overflow-auto list-disc pl-4">{data.errors.map((e, i) => <li key={i}>{e}</li>)}</ul>
              </div>
            )}
            {(data.warnings.length > 0 || data.service_over.length > 0) && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-status-draft">
                <p className="flex items-center gap-1 font-semibold"><AlertTriangle className="w-3.5 h-3.5" /> 확인하세요</p>
                <ul className="mt-1 max-h-40 overflow-auto list-disc pl-4">
                  {data.warnings.map((w, i) => <li key={i}>{w}</li>)}
                  {data.service_over.length > 0 && <li>서비스가 60개를 넘는 정책: {data.service_over.join(', ')}</li>}
                </ul>
              </div>
            )}
            <p className="text-xs text-ds-on-surface-variant">
              장비에 같은 값·같은 존 객체가 있으면 새로 만들지 않고 그 이름을 씁니다(마지막 동기화 기준).
              {data.group_count > 0 && ` 객체가 60개를 넘는 쪽은 새 그룹 ${data.group_count}개로 묶어 정책 배치파일에 함께 적습니다.`}
            </p>
            <label className="flex items-center gap-2 text-xs text-ds-on-surface-variant">
              Comment
              <Input className="flex-1" value={comment} onChange={(e) => setComment(e.target.value)} placeholder="비우면 빈칸 — 모든 새 정책에 같은 값" />
            </label>
          </div>
        )}
        <DialogFooter>
          <button type="button" onClick={onClose} className="h-8 px-3 text-13 font-semibold text-ds-on-surface-variant hover:text-ds-on-surface transition-colors">닫기</button>
          <Button
            variant="outline"
            onClick={() => run('worklist', () => downloadNgfBatchWorklist(deviceId, onlyMine))}
            disabled={!data || data.manual_count === 0 || busy !== null}
          >
            {busy === 'worklist' ? <Loader2 className="animate-spin" /> : <Download />} 작업 목록
          </Button>
          <Button
            onClick={() => run('policies', () => downloadNgfBatchPolicies(deviceId, comment, onlyMine))}
            disabled={!data || data.create_count === 0 || data.errors.length > 0 || busy !== null}
          >
            {busy === 'policies' ? <Loader2 className="animate-spin" /> : <Download />} 정책 배치파일
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
