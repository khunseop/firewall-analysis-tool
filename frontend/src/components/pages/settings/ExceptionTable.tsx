import { useRef, useState } from 'react'
import { toast } from 'sonner'
import { Plus, Trash2, ChevronLeft, ChevronRight, Search, Upload, Download } from 'lucide-react'
import { downloadExceptionExcelTemplate, importExceptionExcel, type ExceptionCategory } from '@/api/settings'

export interface ExceptionItem { id?: string; name?: string; pattern?: string; reason: string; start?: string; until?: string }

export const EX_PAGE_SIZE = 20

export function ExceptionTable({
  title, items, keyField, keyPlaceholder, category, onAdd, onRemove, onUpdate, onBulkAdd, fieldError, description
}: {
  title: string
  items: ExceptionItem[]
  keyField: 'id' | 'name' | 'pattern'
  keyPlaceholder: string
  category?: ExceptionCategory
  onAdd: () => void
  onRemove: (idx: number) => void
  onUpdate: (idx: number, patch: Partial<ExceptionItem>) => void
  onBulkAdd?: (items: ExceptionItem[]) => void
  /** 서버 검증 오류 — (행 번호, 필드) → 문구 */
  fieldError?: (idx: number, field: keyof ExceptionItem) => string | undefined
  description?: string
}) {
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [importing, setImporting] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const handleTemplateDownload = async () => {
    if (!category) return
    try {
      await downloadExceptionExcelTemplate(category)
    } catch {
      toast.error('서식 파일 다운로드에 실패했습니다.')
    }
  }

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file || !category) return
    setImporting(true)
    try {
      const parsed = await importExceptionExcel(category, file)
      onBulkAdd?.(parsed)
      toast.success(`${parsed.length}개 항목이 추가되었습니다.`)
    } catch (err) {
      toast.error((err as Error).message || '엑셀 업로드에 실패했습니다.')
    } finally {
      setImporting(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }


  const withIdx = items.map((item, i) => ({ item, i }))
  const filtered = search
    ? withIdx.filter(({ item }) =>
        [item[keyField], item.reason, item.start, item.until]
          .some(v => String(v ?? '').toLowerCase().includes(search.toLowerCase()))
      )
    : withIdx
  const totalPages = Math.max(1, Math.ceil(filtered.length / EX_PAGE_SIZE))
  const paged = filtered.slice(page * EX_PAGE_SIZE, (page + 1) * EX_PAGE_SIZE)

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs font-semibold text-ds-on-surface">{title}</p>
          {description && <p className="mt-0.5 text-11 text-ds-on-surface-variant">{description}</p>}
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-3 h-3 text-ds-on-surface-variant pointer-events-none" />
            <input
              value={search}
              onChange={(e) => { setSearch(e.target.value); setPage(0) }}
              placeholder="검색"
              aria-label={`${title} 검색`}
              className="h-7 pl-6 pr-2 text-11 bg-white border border-ds-outline-variant/20 rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary w-32"
            />
          </div>
          {category && (
            <>
              <button
                onClick={handleTemplateDownload}
                className="flex items-center gap-1 px-2.5 py-1 text-11 font-medium text-ds-on-surface-variant bg-ds-surface-container border border-ds-outline-variant/30 rounded-lg hover:bg-ds-surface-container-high transition-colors shrink-0"
              >
                <Download className="w-3 h-3" />
                서식 다운로드
              </button>
              <button
                onClick={() => fileInputRef.current?.click()}
                disabled={importing}
                className="flex items-center gap-1 px-2.5 py-1 text-11 font-medium text-ds-on-surface-variant bg-ds-surface-container border border-ds-outline-variant/30 rounded-lg hover:bg-ds-surface-container-high disabled:opacity-50 transition-colors shrink-0"
              >
                <Upload className="w-3 h-3" />
                {importing ? '업로드 중…' : '엑셀 업로드'}
              </button>
              <input
                ref={fileInputRef}
                type="file"
                accept=".xlsx,.xls"
                className="hidden"
                onChange={handleFileChange}
              />
            </>
          )}
          <button
            onClick={onAdd}
            className="flex items-center gap-1 px-2.5 py-1 text-11 font-medium text-ds-tertiary bg-ds-tertiary/8 border border-ds-tertiary/20 rounded-lg hover:bg-ds-tertiary/12 transition-colors shrink-0"
          >
            <Plus className="w-3 h-3" />
            추가
          </button>
        </div>
      </div>
      <div className="overflow-x-auto rounded-lg border border-ds-outline-variant/8">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-ds-outline-variant/8 bg-ds-surface-container-low/30">
              <th className="px-3 py-2 text-11 font-semibold text-ds-on-surface-variant">{keyPlaceholder}</th>
              <th className="px-3 py-2 text-11 font-semibold text-ds-on-surface-variant">사유</th>
              <th className="px-3 py-2 text-11 font-semibold text-ds-on-surface-variant w-28">시작일</th>
              <th className="px-3 py-2 text-11 font-semibold text-ds-on-surface-variant w-28">만료일</th>
              <th className="px-3 py-2 w-10"><span className="sr-only">삭제</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ds-outline-variant/8">
            {paged.map(({ item, i }) => {
              const keyError = fieldError?.(i, keyField)
              const dateError = fieldError?.(i, 'start') ?? fieldError?.(i, 'until')
              return (
              <tr key={i} className={keyError || dateError ? 'bg-status-danger-bg/60' : 'hover:bg-ds-surface-container-low/20'}>
                <td className="px-3 py-1.5 align-top">
                  <input
                    value={(item[keyField] as string) ?? ''}
                    onChange={(e) => onUpdate(i, { [keyField]: e.target.value })}
                    placeholder={keyPlaceholder}
                    aria-label={`${keyPlaceholder} ${i + 1}행`}
                    aria-invalid={!!keyError}
                    className="w-full h-7 px-2 text-xs font-mono bg-white border border-ds-outline-variant/20 rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary aria-[invalid=true]:border-ds-error"
                  />
                  {(keyError || dateError) && <p className="mt-1 text-11 text-ds-error">{keyError ?? dateError}</p>}
                </td>
                <td className="px-3 py-1.5 align-top">
                  <input
                    value={item.reason ?? ''}
                    onChange={(e) => onUpdate(i, { reason: e.target.value })}
                    placeholder="예외 사유"
                    aria-label={`예외 사유 ${i + 1}행`}
                    className="w-full h-7 px-2 text-xs bg-white border border-ds-outline-variant/20 rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary"
                  />
                </td>
                <td className="px-3 py-1.5 align-top">
                  <input
                    type="date"
                    aria-label={`시작일 ${i + 1}행`}
                    value={item.start ?? ''}
                    onChange={(e) => onUpdate(i, { start: e.target.value || undefined })}
                    className="w-full h-7 px-2 text-11 bg-white border border-ds-outline-variant/20 rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary"
                  />
                </td>
                <td className="px-3 py-1.5 align-top">
                  <input
                    type="date"
                    aria-label={`만료일 ${i + 1}행`}
                    value={item.until ?? ''}
                    onChange={(e) => onUpdate(i, { until: e.target.value || undefined })}
                    className="w-full h-7 px-2 text-11 bg-white border border-ds-outline-variant/20 rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary"
                  />
                </td>
                <td className="px-3 py-1.5 text-right align-top">
                  <button onClick={() => onRemove(i)} aria-label={`${i + 1}행 삭제`} title="삭제" className="p-1 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 hover:bg-ds-error/10 text-ds-error transition-colors">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </td>
              </tr>
              )
            })}
            {paged.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-xs text-ds-on-surface-variant italic">
                  {search ? '검색 결과가 없습니다.' : '등록된 항목이 없습니다.'}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-between text-11 text-ds-on-surface-variant">
        <span>{filtered.length}개 항목</span>
        {totalPages > 1 && (
          <div className="flex items-center gap-1">
            <button
              onClick={() => setPage(p => p - 1)}
              disabled={page === 0}
              className="p-0.5 rounded hover:bg-ds-surface-container-high disabled:opacity-30"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <span>{page + 1} / {totalPages}</span>
            <button
              onClick={() => setPage(p => p + 1)}
              disabled={page >= totalPages - 1}
              className="p-0.5 rounded hover:bg-ds-surface-container-high disabled:opacity-30"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>
    </div>
  )
}

// ──────────────────────────────────────────────────────────────────
// 중복정책 예외 테이블 (장비별, 유효기간 기반)
// ──────────────────────────────────────────────────────────────────
