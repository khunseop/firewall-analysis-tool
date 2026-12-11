import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Plus, Trash2, ArrowRight, ArrowLeft } from 'lucide-react'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useConfirm } from '@/components/shared/ConfirmDialog'
import { EmptyState } from '@/components/shared/EmptyState'
import { PageHeader } from '@/components/shared/PageHeader'
import { formatRelativeTime } from '@/lib/utils'
import { DeviceSelectorSingle } from '@/components/shared/DeviceSelector'
import {
  listAnalysisProjects,
  createAnalysisProject,
  deleteAnalysisProject,
  type AnalysisProject,
} from '@/api/analysisProjects'
import { queryKeys } from '@/api/queryKeys'
import { PROJECT_MODULES } from './analysis-modules'

const STATUS_CONFIG: Record<string, { label: string; cls: string }> = {
  draft:     { label: '초안',   cls: 'bg-gray-100 text-gray-600' },
  running:   { label: '작업 중', cls: 'bg-blue-50 text-blue-600' },
  completed: { label: '완료',   cls: 'bg-status-ok-bg text-status-ok' },
}

function StatusBadge({ status, running }: { status: string; running?: boolean }) {
  const cfg = running
    ? { label: '단계 실행 중', cls: 'bg-ds-tertiary/10 text-ds-tertiary' }
    : STATUS_CONFIG[status] ?? { label: status, cls: 'bg-gray-100 text-gray-500' }
  return <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${cfg.cls}`}>{cfg.label}</span>
}

function CreateProjectDialog({ moduleType, moduleLabel, open, onClose }: {
  moduleType: string; moduleLabel: string; open: boolean; onClose: () => void
}) {
  const qc = useQueryClient()
  const [deviceId, setDeviceId] = useState<number | null>(null)
  const [name, setName] = useState('')
  const [memo, setMemo] = useState('')
  const [referenceDate, setReferenceDate] = useState('')

  const mutation = useMutation({
    mutationFn: () => createAnalysisProject(moduleType, deviceId!, name.trim(), memo.trim() || undefined, referenceDate || undefined),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.analysisProjects(moduleType) })
      toast.success('프로젝트가 생성되었습니다.')
      setDeviceId(null); setName(''); setMemo(''); setReferenceDate('')
      onClose()
    },
    onError: (e: Error) => toast.error(e.message),
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!deviceId) { toast.error('장비를 선택하세요.'); return }
    if (!name.trim()) { toast.error('프로젝트명을 입력하세요.'); return }
    mutation.mutate()
  }

  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader><DialogTitle>새 {moduleLabel} 프로젝트</DialogTitle></DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4 py-2">
          <div>
            <Label>장비</Label>
            <div className="mt-1"><DeviceSelectorSingle value={deviceId} onChange={setDeviceId} /></div>
          </div>
          <div>
            <Label>프로젝트명</Label>
            <Input className="mt-1" placeholder="예: 2026-06 정책 삭제" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div>
            <Label>메모 (선택)</Label>
            <Input className="mt-1" placeholder="작업 메모..." value={memo} onChange={(e) => setMemo(e.target.value)} />
          </div>
          <div>
            <Label>
              기준일 (선택)
              <span className="ml-1.5 text-xs font-normal text-ds-on-surface-variant">— 만료·미사용 판단 기준일. 미설정 시 작업 당일 기준</span>
            </Label>
            <Input type="date" className="mt-1" value={referenceDate} onChange={(e) => setReferenceDate(e.target.value)} />
          </div>
          <DialogFooter>
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm rounded-lg border border-ds-outline-variant hover:bg-black/5">취소</button>
            <button type="submit" disabled={mutation.isPending} className="px-4 py-2 text-sm rounded-lg bg-ds-tertiary text-white hover:bg-ds-tertiary/90 disabled:opacity-50">
              {mutation.isPending ? '생성 중...' : '생성'}
            </button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export default function ProjectListPage() {
  const { moduleType } = useParams<{ moduleType: string }>()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { confirm, ConfirmDialogElement } = useConfirm()
  const [createOpen, setCreateOpen] = useState(false)

  const module = PROJECT_MODULES.find((m) => m.type === moduleType)
  const moduleLabel = module?.label ?? moduleType ?? ''

  const { data: projects = [], isLoading } = useQuery({
    queryKey: queryKeys.analysisProjects(moduleType ?? ''),
    queryFn: () => listAnalysisProjects(moduleType!),
    enabled: !!module,
    staleTime: 10_000,
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => deleteAnalysisProject(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.analysisProjects(moduleType ?? '') })
      toast.success('프로젝트가 삭제되었습니다.')
    },
    onError: (e: Error) => toast.error(e.message),
  })

  const handleDelete = async (p: AnalysisProject) => {
    const ok = await confirm({
      title: '프로젝트 삭제',
      description: `"${p.name}" 프로젝트와 모든 저장 파일이 삭제됩니다.`,
      confirmLabel: '삭제',
      variant: 'destructive',
    })
    if (ok) deleteMutation.mutate(p.id)
  }

  if (!moduleType || !module) {
    return (
      <div className="h-full flex items-center justify-center">
        <EmptyState title={`알 수 없는 프로젝트 모듈입니다: ${moduleType ?? ''}`} />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="space-y-2">
        <Link to="/analysis" className="inline-flex items-center gap-1 text-xs text-ds-on-surface-variant hover:text-ds-tertiary">
          <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" /> 분석
        </Link>
        <PageHeader
          title={moduleLabel}
          description={`방화벽별 작업을 프로젝트로 관리합니다.${projects.length > 0 ? ` 프로젝트 ${projects.length}개` : ''}`}
          actions={
            <button onClick={() => setCreateOpen(true)} className="flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-lg bg-ds-tertiary text-white hover:bg-ds-tertiary/90">
              <Plus className="w-4 h-4" />
              새 프로젝트
            </button>
          }
        />
      </div>

      <div className="card rounded-xl overflow-x-auto">
        {isLoading ? (
          <div className="flex items-center justify-center h-32 text-ds-on-surface-variant text-sm">로딩 중...</div>
        ) : projects.length === 0 ? (
          <EmptyState
            title="아직 프로젝트가 없습니다."
            action={<button onClick={() => setCreateOpen(true)} className="text-sm text-ds-tertiary hover:underline">첫 프로젝트 만들기 →</button>}
          />
        ) : (
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="border-b border-ds-outline-variant/30">
                <th className="text-left py-2 px-3 font-medium text-ds-on-surface-variant w-12">#</th>
                <th className="text-left py-2 px-3 font-medium text-ds-on-surface-variant">장비</th>
                <th className="text-left py-2 px-3 font-medium text-ds-on-surface-variant">프로젝트명</th>
                <th className="text-left py-2 px-3 font-medium text-ds-on-surface-variant w-28">상태</th>
                <th className="text-left py-2 px-3 font-medium text-ds-on-surface-variant w-44">작업자</th>
                <th className="text-left py-2 px-3 font-medium text-ds-on-surface-variant w-28">기준일</th>
                <th className="text-left py-2 px-3 font-medium text-ds-on-surface-variant w-28">생성일</th>
                <th className="text-left py-2 px-3 font-medium text-ds-on-surface-variant w-16"></th>
              </tr>
            </thead>
            <tbody>
              {projects.map((p) => (
                <tr
                  key={p.id}
                  onClick={() => navigate(`/analysis/projects/${moduleType}/${p.id}`)}
                  className="border-b border-ds-outline-variant/20 hover:bg-black/[0.02] cursor-pointer group"
                >
                  <td className="py-3 px-3 text-ds-on-surface-variant">{p.id}</td>
                  <td className="py-3 px-3">
                    <div className="font-medium text-ds-on-surface">{p.device_name}</div>
                    <div className="text-xs text-ds-on-surface-variant">{p.device_ip}</div>
                  </td>
                  <td className="py-3 px-3">
                    <div className="font-medium text-ds-on-surface">{p.name}</div>
                    {p.memo && <div className="text-xs text-ds-on-surface-variant truncate max-w-xs">{p.memo}</div>}
                  </td>
                  <td className="py-3 px-3"><StatusBadge status={p.status} running={p.has_running_task} /></td>
                  <td className="py-3 px-3 text-xs">
                    {p.last_worker ? (
                      <>
                        <div className="text-ds-on-surface">
                          {p.last_worker} <span className="text-ds-on-surface-variant">· {formatRelativeTime(p.last_worked_at)}</span>
                        </div>
                        {p.started_by && p.started_by !== p.last_worker && (
                          <div className="text-ds-on-surface-variant">시작: {p.started_by}</div>
                        )}
                      </>
                    ) : (
                      <span className="text-ds-on-surface-muted">아직 실행 안 함</span>
                    )}
                  </td>
                  <td className="py-3 px-3 text-xs">
                    {p.reference_date ? <span className="text-status-warn font-medium">{p.reference_date}</span> : <span className="text-ds-on-surface-muted">당일</span>}
                  </td>
                  <td className="py-3 px-3 text-ds-on-surface-variant text-xs">{new Date(p.created_at).toLocaleDateString('ko-KR')}</td>
                  <td className="py-3 px-3">
                    <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                      <button onClick={(e) => { e.stopPropagation(); handleDelete(p) }} className="p-1 rounded hover:bg-ds-error/10 text-ds-on-surface-variant hover:text-ds-error">
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                      <ArrowRight className="w-3.5 h-3.5 text-ds-on-surface-variant" />
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <CreateProjectDialog moduleType={moduleType} moduleLabel={moduleLabel} open={createOpen} onClose={() => setCreateOpen(false)} />
      {ConfirmDialogElement}
    </div>
  )
}
