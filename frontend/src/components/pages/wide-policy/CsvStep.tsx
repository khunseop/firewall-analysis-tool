import { useRef } from 'react'
import { AlertCircle, FileUp, Loader2, Play } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import type { ColumnMapping } from '@/api/widePolicy'

const NONE = '__none__'

const MAPPING_FIELDS: { key: keyof ColumnMapping; label: string; required?: boolean; zone?: boolean }[] = [
  { key: 'src_ip', label: '출발지 IP', required: true },
  { key: 'dst_ip', label: '목적지 IP', required: true },
  { key: 'protocol', label: '프로토콜', required: true },
  { key: 'dst_port', label: '목적지 포트', required: true },
  { key: 'src_zone', label: '출발지존', zone: true },
  { key: 'dst_zone', label: '목적지존', zone: true },
  { key: 'application', label: '애플리케이션', required: true },
  { key: 'time', label: '시간' },
]

interface Props {
  csv: { filename: string; size: number } | null
  header: string[]
  hideZones: boolean
  mapping: ColumnMapping
  onMappingChange: (key: keyof ColumnMapping, value: string | null) => void
  logPeriod: string
  onLogPeriodChange: (v: string) => void
  uploading: boolean
  onUpload: (file: File) => void
  /** 실행을 막는 이유. null이면 실행 가능 */
  blockReason: string | null
  starting: boolean
  running: boolean
  onRun: () => void
  failure: string | null
}

const formatSize = (n: number) =>
  n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)}MB` : `${Math.max(1, Math.round(n / 1024))}KB`

export function CsvStep({
  csv, header, hideZones, mapping, onMappingChange, logPeriod, onLogPeriodChange,
  uploading, onUpload, blockReason, starting, running, onRun, failure,
}: Props) {
  const fileRef = useRef<HTMLInputElement>(null)
  const fields = MAPPING_FIELDS.filter((f) => !(hideZones && f.zone))

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <input
          ref={fileRef}
          type="file"
          accept=".csv,text/csv"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) onUpload(file)
            e.target.value = ''
          }}
        />
        <Button variant="outline" size="sm" onClick={() => fileRef.current?.click()} disabled={uploading || running}>
          {uploading ? <Loader2 className="animate-spin" /> : <FileUp />}
          {uploading ? '올리는 중…' : '파일 선택'}
        </Button>
        {csv ? (
          <span className="text-13 text-ds-on-surface">
            {csv.filename} <span className="text-xs text-ds-on-surface-variant">({formatSize(csv.size)})</span>
          </span>
        ) : (
          <span className="text-xs text-ds-on-surface-variant">300MB까지 올릴 수 있습니다.</span>
        )}
      </div>

      {csv && (
        <>
          <div>
            <p className="mb-1.5 text-xs font-semibold text-ds-on-surface-variant">열 짝짓기</p>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-x-3 gap-y-2">
              {fields.map((f) => (
                <label key={f.key} className="space-y-1">
                  <span className="block text-xs text-ds-on-surface-variant">
                    {f.label}{f.required && <span className="text-ds-error"> *</span>}
                  </span>
                  <Select
                    value={mapping[f.key] ?? NONE}
                    onValueChange={(v) => onMappingChange(f.key, v === NONE ? null : v)}
                    disabled={running}
                  >
                    <SelectTrigger aria-label={f.label}><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value={NONE}>—</SelectItem>
                      {header.filter((h) => h.trim()).map((h) => (
                        <SelectItem key={h} value={h}>{h}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </label>
              ))}
            </div>
            {hideZones && <p className="mt-1.5 text-11 text-ds-on-surface-muted">SECUI NGF 장비는 존을 보지 않아 존 열을 쓰지 않습니다.</p>}
          </div>

          <div className="flex items-end gap-3 flex-wrap">
            <label className="space-y-1">
              <span className="block text-xs text-ds-on-surface-variant">로그 기간</span>
              <Input
                value={logPeriod}
                onChange={(e) => onLogPeriodChange(e.target.value)}
                placeholder="예: 2026-11-01~2026-11-30"
                className="w-64"
                disabled={running}
              />
            </label>
            <p className="pb-2 text-11 text-ds-on-surface-muted">비워 두면 시간 열의 처음~끝 날짜를 설명에 자동으로 넣습니다.</p>
            <div className="ml-auto flex items-center gap-2">
              {blockReason && <span className="text-xs text-ds-on-surface-variant">{blockReason}</span>}
              <Button variant="gradient" onClick={onRun} disabled={!!blockReason || starting || running}>
                {starting || running ? <Loader2 className="animate-spin" /> : <Play />}
                분석 실행
              </Button>
            </div>
          </div>
        </>
      )}

      {failure && (
        <p className="flex items-start gap-1.5 rounded-lg border border-status-danger-line bg-status-danger-bg px-3 py-2 text-xs text-status-danger">
          <AlertCircle className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
          <span>분석에 실패했습니다: {failure}</span>
        </p>
      )}
    </div>
  )
}
