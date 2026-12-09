import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { useConfirm } from '@/components/shared/ConfirmDialog'
import { queryKeys } from '@/api/queryKeys'
import {
  applySystemImport, changeKey, getSavedDashboardUrl, previewSystemImport, saveDashboardUrl,
  type ApplyResult, type FieldChange, type SystemImportPreview,
} from '@/api/systemImport'
import { errorMessage } from '@/lib/errorMessage'
import { SystemImportPreviewView } from './SystemImportPreviewView'

type Source = 'dashboard' | 'paste'
const SOURCE_LABELS: Record<Source, string> = { dashboard: '대시보드에서 읽기', paste: '엑셀 붙여넣기' }

const countDevices = (changes: FieldChange[]) => new Set(changes.map((c) => c.device_id)).size

/** 시스템 현황(대시보드 또는 붙여넣은 현황 엑셀)으로 FAT 장비 정보를 갱신한다. 미리보기 → 선택 적용 → (필요 시) 되돌리기. */
export function SystemImportDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const { confirm, ConfirmDialogElement } = useConfirm()
  const saved = useQuery({ queryKey: queryKeys.systemDashboardUrl, queryFn: getSavedDashboardUrl })
  const [urlEdit, setUrlEdit] = useState<string | null>(null)
  const url = urlEdit ?? saved.data ?? ''
  const [source, setSource] = useState<Source>('dashboard')
  const [pasted, setPasted] = useState('')

  const [preview, setPreview] = useState<SystemImportPreview | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [confirmConnection, setConfirmConnection] = useState(false)
  const [result, setResult] = useState<ApplyResult | null>(null)

  const refreshDevices = () => queryClient.invalidateQueries({ queryKey: queryKeys.devices })

  const previewMutation = useMutation({
    mutationFn: async () => {
      if (source === 'paste') return previewSystemImport({ pastedText: pasted })
      const data = await previewSystemImport({ baseUrl: url.trim() })
      // 읽기에 성공한 주소만 저장한다 (잘못된 주소가 설정에 남지 않게)
      if (url.trim() && url.trim() !== (saved.data ?? '')) {
        await saveDashboardUrl(url)
        await queryClient.invalidateQueries({ queryKey: queryKeys.systemDashboardUrl })
        await queryClient.invalidateQueries({ queryKey: queryKeys.settings })
      }
      return data
    },
    onSuccess: (data) => {
      setPreview(data)
      setSelected(new Set(data.diffs.flatMap((d) => d.changes).map(changeKey)))
      setConfirmConnection(false)
      setResult(null)
    },
    onError: (e: unknown) => toast.error(errorMessage(
      e,
      source === 'paste' ? '붙여넣은 내용을 읽지 못했습니다.' : '대시보드를 읽지 못했습니다. 주소와 네트워크를 확인하세요.',
    )),
  })

  const selectedChanges = useMemo(
    () => (preview?.diffs ?? []).flatMap((d) => d.changes).filter((c) => selected.has(changeKey(c))),
    [preview, selected],
  )
  const connectionCount = countDevices(selectedChanges.filter((c) => c.kind === 'connection'))

  const applyMutation = useMutation({
    mutationFn: () => applySystemImport(selectedChanges, connectionCount > 0 && confirmConnection),
    onSuccess: async (r) => {
      setResult(r)
      setPreview(null)
      await refreshDevices()
      toast.success(`${r.applied.length}건을 적용했습니다.`)
    },
    onError: (e: unknown) => toast.error(errorMessage(e, '적용하지 못했습니다. 잠시 후 다시 시도하세요.')),
  })

  const undoMutation = useMutation({
    mutationFn: () => applySystemImport(result!.reverse, result!.reverse.some((c) => c.kind === 'connection')),
    onSuccess: async (r) => {
      setResult(null)
      await refreshDevices()
      const skipped = r.skipped_conflicts.length + r.skipped_invalid.length
      toast.success(`${r.applied.length}건을 되돌렸습니다.${skipped ? ` (그 사이 바뀌어 건너뜀 ${skipped}건)` : ''}`)
    },
    onError: (e: unknown) => toast.error(errorMessage(e, '되돌리지 못했습니다. 잠시 후 다시 시도하세요.')),
  })

  const toggle = (keys: string[]) =>
    setSelected((prev) => {
      const next = new Set(prev)
      const all = keys.every((k) => next.has(k))
      keys.forEach((k) => (all ? next.delete(k) : next.add(k)))
      return next
    })

  // 되돌리기 정보는 이 창 안에만 있으므로, 적용 결과가 남아 있는 채로 닫으면 한 번 확인한다
  const handleClose = async () => {
    if (result && result.reverse.length > 0) {
      const ok = await confirm({
        title: '창을 닫을까요?',
        description: '닫으면 이번에 적용한 변경을 이 화면에서 되돌릴 수 없습니다. (적용 내용은 알림 기록에 남아 있습니다)',
        confirmLabel: '닫기',
        cancelLabel: '계속 보기',
      })
      if (!ok) return
    }
    onClose()
  }

  const canApply = selectedChanges.length > 0 && (connectionCount === 0 || confirmConnection) && !applyMutation.isPending

  return (
    <Dialog open onOpenChange={(next) => { if (!next) void handleClose() }}>
      <DialogContent className="max-h-[88vh] max-w-3xl overflow-y-auto bg-ds-surface-container-lowest">
        <DialogHeader>
          <DialogTitle className="font-headline text-ds-on-surface">시스템 현황 가져오기</DialogTitle>
        </DialogHeader>

        <div role="radiogroup" aria-label="가져올 곳" className="flex gap-1 rounded-md bg-ds-surface-container-low p-1 self-start">
          {(Object.keys(SOURCE_LABELS) as Source[]).map((s) => (
            <button
              key={s}
              type="button"
              role="radio"
              aria-checked={source === s}
              onClick={() => setSource(s)}
              className={`rounded px-3 py-1 text-xs font-semibold transition-colors ${
                source === s ? 'bg-white text-ds-on-surface shadow-sm' : 'text-ds-on-surface-variant hover:text-ds-on-surface'
              }`}
            >
              {SOURCE_LABELS[s]}
            </button>
          ))}
        </div>

        {source === 'paste' ? (
          <form
            className="space-y-2"
            onSubmit={(e) => { e.preventDefault(); if (pasted.trim()) previewMutation.mutate() }}
          >
            <Textarea
              value={pasted}
              onChange={(e) => setPasted(e.target.value)}
              placeholder="현황 파일에서 머리글 줄부터 A~AP 열을 통째로 복사해 붙여넣으세요."
              aria-label="현황 엑셀 붙여넣기"
              spellCheck={false}
              className="h-32 resize-y bg-white border-ds-outline-variant/30 font-mono text-xs whitespace-pre"
            />
            <div className="flex items-center justify-between gap-2">
              <span className="text-11 text-ds-on-surface-variant">
                {pasted.trim() ? `${pasted.trim().split('\n').length.toLocaleString()}줄` : '열 위치(A~AP)로 읽습니다. 일부 열만 복사하면 값이 다른 칸으로 들어갑니다.'}
              </span>
              <Button type="submit" variant="gradient" size="auto" disabled={!pasted.trim() || previewMutation.isPending} className="shrink-0 px-4 py-2 text-sm font-bold rounded-md">
                {previewMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : '미리보기'}
              </Button>
            </div>
          </form>
        ) : (
        <form
          className="flex items-center gap-2"
          onSubmit={(e) => { e.preventDefault(); if (url.trim()) previewMutation.mutate() }}
        >
          <Input
            value={url}
            onChange={(e) => setUrlEdit(e.target.value)}
            placeholder="http://대시보드주소:5012"
            aria-label="시스템 현황 대시보드 주소"
            className="bg-white border-ds-outline-variant/30 text-sm"
          />
          <Button type="submit" variant="gradient" size="auto" disabled={!url.trim() || previewMutation.isPending} className="shrink-0 px-4 py-2 text-sm font-bold rounded-md">
            {previewMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : '불러오기'}
          </Button>
        </form>
        )}
        <p className="text-11 text-ds-on-surface-variant">
          FAT에 이미 있는 장비의 정보만 고치며 새 장비는 등록하지 않습니다. 아래 미리보기에서 고른 항목만 반영되고, 반영 후에는 되돌릴 수 있습니다.
        </p>

        {preview && <SystemImportPreviewView preview={preview} selected={selected} onToggle={toggle} />}

        {result && (
          <div className="rounded-lg border border-ds-outline-variant/30 p-3 text-sm">
            <div className="font-semibold text-ds-on-surface">{result.applied.length}건 적용 완료</div>
            <div className="mt-1 text-xs text-ds-on-surface-variant">
              그 사이 값이 바뀌어 건너뜀 {result.skipped_conflicts.length}건 · 적용할 수 없어 제외 {result.skipped_invalid.length}건
              {result.applied.some((c) => c.kind === 'connection') && ' · IP/벤더가 바뀐 장비는 연결 테스트를 권장합니다.'}
            </div>
          </div>
        )}

        <DialogFooter className="items-center gap-3">
          {preview && connectionCount > 0 && (
            <label className="mr-auto flex cursor-pointer items-center gap-2 text-xs text-ds-error">
              <Checkbox checked={confirmConnection} onCheckedChange={(v) => setConfirmConnection(!!v)} />
              연결 정보(IP·벤더)가 바뀌는 장비 {connectionCount}대를 확인했습니다
            </label>
          )}
          {result && result.reverse.length > 0 && (
            <Button variant="subtle" size="auto" onClick={() => undoMutation.mutate()} disabled={undoMutation.isPending} className="px-4 py-2 text-sm rounded-md">
              {undoMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : '되돌리기'}
            </Button>
          )}
          {preview && (
            <Button variant="gradient" size="auto" onClick={() => applyMutation.mutate()} disabled={!canApply} className="px-5 py-2 text-sm font-bold rounded-md">
              {applyMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : `선택한 ${selectedChanges.length}건 적용`}
            </Button>
          )}
          <Button variant="subtle" size="auto" onClick={() => void handleClose()} className="px-4 py-2 text-sm rounded-md">닫기</Button>
        </DialogFooter>
      </DialogContent>
      {ConfirmDialogElement}
    </Dialog>
  )
}
