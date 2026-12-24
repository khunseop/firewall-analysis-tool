import { useRef, useState } from 'react'
import { toast } from 'sonner'
import { Upload, CheckCircle2, Loader2, Info } from 'lucide-react'
import { uploadExternalFile } from '@/api/deletionWorkflow'
import type { ProjectFileState } from '@/api/analysisProjects'
import { Button } from '@/components/ui/button'

export function ExternalFileUpload({
  projectId, taskId, slot, label, required, hint, existingFile, onUploaded,
}: {
  projectId: number; taskId: number; slot: string; label: string
  required: boolean; hint?: string; existingFile?: ProjectFileState; onUploaded: () => void
}) {
  const fileRef = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)

  const handleFile = async (file: File) => {
    setUploading(true)
    try {
      await uploadExternalFile(projectId, taskId, slot, file)
      toast.success(`${label} 업로드 완료`)
      onUploaded()
    } catch (e: unknown) {
      toast.error((e as Error).message)
    } finally {
      setUploading(false)
    }
  }

  return (
    <div className="flex items-center gap-2 text-xs flex-wrap">
      <span className="text-ds-on-surface-variant">
        {label}{required ? ' (필수)' : ' (선택)'}:
      </span>
      {existingFile ? (
        <span className="text-status-ok flex items-center gap-1">
          <CheckCircle2 className="w-3 h-3" /> {existingFile.filename}
        </span>
      ) : (
        <span className="text-ds-on-surface-muted">미업로드</span>
      )}
      <Button size="sm" variant="subtle" onClick={() => fileRef.current?.click()} disabled={uploading} title={hint}>
        {uploading ? <Loader2 className="animate-spin" /> : <Upload />}
        {existingFile ? '교체' : '업로드'}
      </Button>
      <input ref={fileRef} type="file" className="hidden"
        onChange={(e) => e.target.files?.[0] && handleFile(e.target.files[0])} />
      {hint && !existingFile && (
        <span className="w-full flex items-start gap-1 text-10 text-ds-on-surface-muted ml-1">
          <Info className="w-3 h-3 mt-px shrink-0" aria-hidden="true" />{hint}
        </span>
      )}
    </div>
  )
}

// ── 컴포넌트: 태스크 카드 ────────────────────────────────────────────────────
