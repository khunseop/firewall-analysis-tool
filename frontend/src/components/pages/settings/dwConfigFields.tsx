import { useContext, useState } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { DwFormContext, fieldId, type DwForm } from './dwConfigModel'

/**
 * 삭제 워크플로우 설정 화면의 입력 필드. 각 필드는 설정 경로(`policy_processing.aggregation.final_columns` 등)
 * 하나에 묶이고, 값과 서버 검증 오류는 DwFormContext에서 경로로 찾는다 — 섹션마다 값을 내려보내지 않으려고.
 */

function useDwForm(): DwForm {
  const form = useContext(DwFormContext)
  if (!form) throw new Error('DwFormContext 밖에서 설정 필드를 쓸 수 없습니다.')
  return form
}

const INPUT_BASE = 'h-8 px-2.5 text-xs bg-white border border-ds-outline-variant/30 rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40 focus:border-ds-tertiary aria-[invalid=true]:border-ds-error'
const INPUT = `w-full ${INPUT_BASE}`

function FieldShell({ path, label, hint, error, children, className = '' }: {
  path: string; label: string; hint?: React.ReactNode; error?: string; children: React.ReactNode; className?: string
}) {
  const id = fieldId(path)
  return (
    <div className={`min-w-0 scroll-mt-24 ${className}`}>
      <label htmlFor={id} className="block text-xs font-semibold text-ds-on-surface">{label}</label>
      {hint && <p id={`${id}-hint`} className="mt-0.5 text-11 leading-relaxed text-ds-on-surface-variant">{hint}</p>}
      <div className="mt-1.5">{children}</div>
      {error && <p id={`${id}-error`} className="mt-1 text-11 font-medium text-ds-error">{error}</p>}
    </div>
  )
}

function describedBy(path: string, hint: unknown, error: unknown) {
  const id = fieldId(path)
  return [hint ? `${id}-hint` : '', error ? `${id}-error` : ''].filter(Boolean).join(' ') || undefined
}

export function TextField({ path, label, hint, placeholder, mono, className }: {
  path: string; label: string; hint?: React.ReactNode; placeholder?: string; mono?: boolean; className?: string
}) {
  const form = useDwForm()
  const error = form.errors[path]
  const value = form.get(path)
  return (
    <FieldShell path={path} label={label} hint={hint} error={error} className={className}>
      <input
        id={fieldId(path)}
        value={typeof value === 'string' ? value : ''}
        onChange={(e) => form.set(path, e.target.value)}
        placeholder={placeholder}
        spellCheck={false}
        aria-invalid={!!error}
        aria-describedby={describedBy(path, hint, error)}
        className={`${INPUT} ${mono ? 'font-mono' : ''}`}
      />
    </FieldShell>
  )
}

export function NumberField({ path, label, hint, min, max, unit }: {
  path: string; label: string; hint?: React.ReactNode; min: number; max: number; unit?: string
}) {
  const form = useDwForm()
  const error = form.errors[path]
  const value = form.get(path)
  return (
    <FieldShell path={path} label={label} hint={hint} error={error}>
      <div className="flex items-center gap-2">
        <input
          id={fieldId(path)}
          type="number" min={min} max={max}
          value={typeof value === 'number' ? value : ''}
          // 빈 칸은 그대로 두어 서버 검증이 "정수여야 합니다"로 알려 준다
          onChange={(e) => form.set(path, e.target.value === '' ? null : Number(e.target.value))}
          aria-invalid={!!error}
          aria-describedby={describedBy(path, hint, error)}
          className={`${INPUT_BASE} w-24 text-right tabular-nums`}
        />
        {unit && <span className="text-xs text-ds-on-surface-variant">{unit}</span>}
      </div>
    </FieldShell>
  )
}

export function ColorField({ path, label }: { path: string; label: string }) {
  const form = useDwForm()
  const error = form.errors[path]
  const value = typeof form.get(path) === 'string' ? form.get(path) as string : ''
  const valid = /^[0-9A-Fa-f]{6}$/.test(value)
  return (
    <FieldShell path={path} label={label} error={error}>
      <div className="flex items-center gap-2">
        <span
          aria-hidden
          className="w-8 h-8 shrink-0 rounded-lg border border-ds-outline-variant/30"
          style={{ background: valid ? `#${value}` : 'repeating-linear-gradient(45deg,#fff,#fff 4px,#f0f4f7 4px,#f0f4f7 8px)' }}
        />
        <input
          id={fieldId(path)}
          value={value}
          onChange={(e) => form.set(path, e.target.value.replace(/^#/, '').toUpperCase())}
          maxLength={7}
          spellCheck={false}
          aria-invalid={!!error}
          aria-describedby={describedBy(path, null, error)}
          className={`${INPUT_BASE} w-28 font-mono uppercase`}
        />
      </div>
    </FieldShell>
  )
}

/** 한 줄에 하나씩 적는 목록(컬럼 이름 등). 순서가 그대로 저장된다. */
export function ListField({ path, label, hint, placeholder, rows = 6 }: {
  path: string; label: string; hint?: React.ReactNode; placeholder?: string; rows?: number
}) {
  const form = useDwForm()
  const error = form.errors[path]
  const initial = form.get(path)
  // 줄바꿈을 치는 중에도 빈 줄이 사라지지 않도록 글은 따로 들고, 저장 값은 빈 줄을 뺀 목록으로 둔다.
  // 서버 값으로 되돌릴 때는 부모가 key를 바꿔 다시 마운트한다.
  const [text, setText] = useState(() => (Array.isArray(initial) ? initial.map(String).join('\n') : ''))
  const count = text.split('\n').filter((l) => l.trim()).length
  return (
    <FieldShell path={path} label={label} hint={hint} error={error}>
      <textarea
        id={fieldId(path)}
        value={text}
        onChange={(e) => {
          setText(e.target.value)
          form.set(path, e.target.value.split('\n').map((l) => l.trim()).filter(Boolean))
        }}
        rows={rows}
        placeholder={placeholder}
        spellCheck={false}
        aria-invalid={!!error}
        aria-describedby={describedBy(path, hint, error)}
        className={`${INPUT} h-auto py-2 font-mono leading-relaxed resize-y`}
      />
      <p className="mt-1 text-11 text-ds-on-surface-muted tabular-nums">{count}개 항목 · 한 줄에 하나</p>
    </FieldShell>
  )
}

type MapRow = { key: string; value: string }

/** 원래 값 → 바꿀 값 짝(컬럼 이름 바꾸기, 메일 도메인 대응 등) */
export function MapField({ path, label, hint, keyLabel, valueLabel, keyPlaceholder, valuePlaceholder }: {
  path: string; label: string; hint?: React.ReactNode
  keyLabel: string; valueLabel: string; keyPlaceholder?: string; valuePlaceholder?: string
}) {
  const form = useDwForm()
  const initial = form.get(path)
  // 키를 고치는 중에 같은 키가 잠깐 겹쳐도 행이 합쳐지지 않도록 행 목록을 따로 든다.
  const [rows, setRows] = useState<MapRow[]>(() =>
    initial && typeof initial === 'object' && !Array.isArray(initial)
      ? Object.entries(initial as Record<string, unknown>).map(([key, value]) => ({ key, value: String(value ?? '') }))
      : [])

  const keys = rows.map((r) => r.key.trim())
  const duplicate = new Set(keys.filter((k, i) => k && keys.indexOf(k) !== i))
  const emptyKey = rows.some((r) => !r.key.trim() && r.value.trim())
  const localError = duplicate.size > 0
    ? `같은 ${keyLabel}이(가) 두 번 있습니다: ${[...duplicate].join(', ')}`
    : emptyKey ? `${keyLabel}이(가) 빈 행이 있습니다.` : null
  const error = form.errors[path] ?? localError ?? undefined

  const commit = (next: MapRow[]) => {
    setRows(next)
    const obj: Record<string, string> = {}
    for (const r of next) if (r.key.trim()) obj[r.key.trim()] = r.value.trim()
    form.set(path, obj)
    const k = next.map((r) => r.key.trim())
    const dup = k.some((x, i) => x && k.indexOf(x) !== i)
    const empty = next.some((r) => !r.key.trim() && r.value.trim())
    form.reportLocalError(path, dup || empty ? `${label}: 키를 확인하세요.` : null)
  }

  return (
    <FieldShell path={path} label={`${label} (${rows.length})`} hint={hint} error={error}>
      <div id={fieldId(path)} className="rounded-lg border border-ds-outline-variant/15 overflow-hidden">
        {/* 행이 많아도(예: 별칭 수십 개) 섹션이 끝없이 길어지지 않게 표 안에서 스크롤한다 */}
        <div className="max-h-[22rem] overflow-y-auto">
        <table className="w-full text-left border-collapse">
          <thead className="sticky top-0 z-10">
            <tr className="bg-ds-surface-container-low border-b border-ds-outline-variant/15">
              <th scope="col" className="px-2.5 py-1.5 text-11 font-semibold text-ds-on-surface-variant">{keyLabel}</th>
              <th scope="col" className="px-2.5 py-1.5 text-11 font-semibold text-ds-on-surface-variant">{valueLabel}</th>
              <th scope="col" className="w-9"><span className="sr-only">삭제</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ds-outline-variant/10">
            {rows.map((r, i) => (
              <tr key={i}>
                <td className="px-2 py-1">
                  <input
                    value={r.key}
                    onChange={(e) => commit(rows.map((x, j) => j === i ? { ...x, key: e.target.value } : x))}
                    placeholder={keyPlaceholder}
                    aria-label={`${label} ${keyLabel} ${i + 1}행`}
                    aria-invalid={duplicate.has(r.key.trim()) || (!r.key.trim() && !!r.value.trim())}
                    spellCheck={false}
                    className={`${INPUT} h-7 font-mono`}
                  />
                </td>
                <td className="px-2 py-1">
                  <input
                    value={r.value}
                    onChange={(e) => commit(rows.map((x, j) => j === i ? { ...x, value: e.target.value } : x))}
                    placeholder={valuePlaceholder}
                    aria-label={`${label} ${valueLabel} ${i + 1}행`}
                    spellCheck={false}
                    className={`${INPUT} h-7 font-mono`}
                  />
                </td>
                <td className="pr-2 py-1 text-right">
                  <button
                    type="button"
                    onClick={() => commit(rows.filter((_, j) => j !== i))}
                    aria-label={`${label} ${i + 1}행 삭제`}
                    className="p-1.5 rounded-lg text-ds-on-surface-variant hover:bg-status-danger-bg hover:text-ds-error transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-tertiary/40"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr><td colSpan={3} className="px-3 py-4 text-center text-11 text-ds-on-surface-variant">등록된 항목이 없습니다.</td></tr>
            )}
          </tbody>
        </table>
        </div>
        <button
          type="button"
          onClick={() => commit([...rows, { key: '', value: '' }])}
          className="w-full flex items-center justify-center gap-1 py-1.5 text-11 font-medium text-ds-tertiary border-t border-ds-outline-variant/15 hover:bg-ds-tertiary/5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ds-tertiary/40"
        >
          <Plus className="w-3 h-3" />행 추가
        </button>
      </div>
    </FieldShell>
  )
}
