import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Loader2, Plus, RotateCcw, Trash2 } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { notify } from '@/lib/notify'
import { queryKeys } from '@/api/queryKeys'
import {
  getServiceGroups, resetServiceGroups, saveServiceGroups,
  type ServiceGroup, type ServiceGroupsResponse,
} from '@/api/widePolicy'

interface Row { name: string; code: string; services: string; applications: string }

const toRows = (groups: ServiceGroup[]): Row[] =>
  groups.map((g) => ({ name: g.name, code: g.code, services: g.services.join(', '), applications: g.applications.join(', ') }))

const split = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)

function GroupsForm({ initial, onClose }: { initial: ServiceGroupsResponse; onClose: () => void }) {
  const qc = useQueryClient()
  const [rows, setRows] = useState<Row[]>(() => toRows(initial.groups))
  const [isDefault, setIsDefault] = useState(initial.is_default)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<'save' | 'reset' | null>(null)

  const update = (i: number, patch: Partial<Row>) =>
    setRows((prev) => prev.map((r, j) => (j === i ? { ...r, ...patch } : r)))

  const save = async () => {
    setBusy('save')
    setError(null)
    try {
      const res = await saveServiceGroups(
        rows.map((r) => ({ name: r.name.trim(), code: r.code.trim(), services: split(r.services), applications: split(r.applications) })),
      )
      qc.setQueryData(queryKeys.widePolicyServiceGroups, res)
      notify('묶음표 저장', `서비스 묶음 ${res.groups.length}개를 저장했습니다. 다시 계산하면 반영됩니다.`, 'success')
      onClose()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(null)
    }
  }

  const reset = async () => {
    setBusy('reset')
    setError(null)
    try {
      const res = await resetServiceGroups()
      qc.setQueryData(queryKeys.widePolicyServiceGroups, res)
      setRows(toRows(res.groups))
      setIsDefault(true)
      notify('묶음표 초기화', '서비스 묶음을 기본값으로 되돌렸습니다.', 'info')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <div className="max-h-[60vh] overflow-auto space-y-2">
        <div className="grid grid-cols-[10rem_9rem_1fr_1fr_2rem] gap-2 text-xs font-semibold text-ds-on-surface-variant">
          <span>이름</span><span>영어 코드</span><span>서비스 (쉼표로 구분, 예: tcp/80, tcp/8000-8080)</span><span>애플리케이션 (쉼표로 구분)</span><span />
        </div>
        {rows.map((r, i) => (
          <div key={i} className="grid grid-cols-[10rem_9rem_1fr_1fr_2rem] gap-2 items-center">
            <Input value={r.name} onChange={(e) => update(i, { name: e.target.value })} aria-label={`${i + 1}번째 묶음 이름`} />
            <Input value={r.code} onChange={(e) => update(i, { code: e.target.value })} aria-label={`${i + 1}번째 묶음 영어 코드`} />
            <Input value={r.services} onChange={(e) => update(i, { services: e.target.value })} aria-label={`${i + 1}번째 묶음 서비스`} />
            <Input value={r.applications} onChange={(e) => update(i, { applications: e.target.value })} aria-label={`${i + 1}번째 묶음 애플리케이션`} />
            <Button
              variant="ghost" size="icon" aria-label={`${i + 1}번째 묶음 삭제`}
              onClick={() => setRows((prev) => prev.filter((_, j) => j !== i))}
            >
              <Trash2 />
            </Button>
          </div>
        ))}
        <Button variant="outline" onClick={() => setRows((prev) => [...prev, { name: '', code: '', services: '', applications: '' }])}>
          <Plus /> 묶음 추가
        </Button>
        <p className="text-11 text-ds-on-surface-muted">
          영어 코드는 정책명에 쓰입니다 (영문·숫자·-·_). {isDefault ? '지금은 기본값을 쓰고 있습니다.' : '저장한 묶음표를 쓰고 있습니다.'} 어느 묶음에도 없는 통신은 포트 번호에 따라 기타 묶음으로 분류됩니다. 서비스 칸에 icmp만 적으면 ICMP 묶음이 되어, 애플리케이션 칸에 적은 앱(예: ping, traceroute)으로 찍힌 ICMP 로그를 모읍니다.
        </p>
      </div>
      {error && <p className="text-xs text-ds-error whitespace-pre-wrap">{error}</p>}
      <DialogFooter className="sm:justify-between">
        <Button variant="outline" onClick={reset} disabled={busy !== null}>
          {busy === 'reset' ? <Loader2 className="animate-spin" /> : <RotateCcw />} 기본값으로 되돌리기
        </Button>
        <div className="flex gap-2">
          <Button variant="ghost" onClick={onClose} disabled={busy !== null}>취소</Button>
          <Button variant="gradient" onClick={save} disabled={busy !== null}>
            {busy === 'save' && <Loader2 className="animate-spin" />} 저장
          </Button>
        </div>
      </DialogFooter>
    </>
  )
}

export function ServiceGroupsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.widePolicyServiceGroups,
    queryFn: getServiceGroups,
    enabled: open,
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-4xl bg-ds-surface-container-lowest">
        <DialogHeader>
          <DialogTitle className="font-headline">묶음표 편집</DialogTitle>
          <DialogDescription className="text-xs">
            통신을 서비스별 분석정책으로 나눌 때 쓰는 묶음입니다. 모든 프로젝트에 함께 적용됩니다.
          </DialogDescription>
        </DialogHeader>
        {isLoading ? (
          <p className="flex items-center gap-1.5 text-13 text-ds-on-surface-variant">
            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> 불러오는 중…
          </p>
        ) : error ? (
          <p className="text-xs text-ds-error">{(error as Error).message}</p>
        ) : data && open ? (
          <GroupsForm initial={data} onClose={() => onOpenChange(false)} />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}
