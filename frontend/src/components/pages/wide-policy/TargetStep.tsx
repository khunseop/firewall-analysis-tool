import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, Loader2, Search } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { queryKeys } from '@/api/queryKeys'
import { searchWidePolicyPolicies, type TargetScope, type WidePolicyPolicy } from '@/api/widePolicy'

interface Props {
  projectId: number
  selected: WidePolicyPolicy | null
  scope: TargetScope | null
  policyMissing: boolean
  saving: boolean
  disabled: boolean
  onSelect: (policy: WidePolicyPolicy) => void
}

function Warning({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-start gap-1.5 text-xs text-status-warn">
      <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </p>
  )
}

export function TargetStep({ projectId, selected, scope, policyMissing, saving, disabled, onSelect }: Props) {
  const [text, setText] = useState('')
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)

  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 300)
    return () => clearTimeout(t)
  }, [text])

  const { data: policies = [], isFetching } = useQuery({
    queryKey: queryKeys.widePolicyPolicies(projectId, q),
    queryFn: () => searchWidePolicyPolicies(projectId, q),
    enabled: open,
  })

  const pick = (p: WidePolicyPolicy) => {
    setOpen(false)
    setText('')
    onSelect(p)
  }

  return (
    <div className="space-y-2">
      <div className="flex items-start gap-3 flex-wrap">
        <div className="relative w-72">
          <Search className="absolute left-2.5 top-2 w-4 h-4 text-ds-on-surface-muted" aria-hidden="true" />
          <Input
            value={text}
            onChange={(e) => { setText(e.target.value); setOpen(true) }}
            onFocus={() => setOpen(true)}
            onBlur={() => setTimeout(() => setOpen(false), 150)}
            placeholder={selected?.rule_name ?? scope?.rule_name ?? '정책 이름으로 검색'}
            disabled={disabled || saving}
            className="pl-8"
            aria-label="대상 정책 검색"
          />
          {open && (
            <div className="absolute z-20 mt-1 w-[32rem] max-h-72 overflow-auto rounded-lg border border-ds-outline-variant/30 bg-white shadow-lg">
              {isFetching && policies.length === 0 ? (
                <p className="px-3 py-2 text-xs text-ds-on-surface-variant">찾는 중…</p>
              ) : policies.length === 0 ? (
                <p className="px-3 py-2 text-xs text-ds-on-surface-variant">맞는 정책이 없습니다.</p>
              ) : (
                policies.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => pick(p)}
                    className="block w-full text-left px-3 py-1.5 hover:bg-ds-surface-container-low"
                  >
                    <span className="text-13 text-ds-on-surface">{p.rule_name}</span>
                    <span className="ml-2 text-11 text-ds-on-surface-muted">
                      순번 {p.seq ?? '-'} · 출발지 {p.source || '-'} · 목적지 {p.destination || '-'} · 서비스 {p.service || '-'}
                    </span>
                  </button>
                ))
              )}
            </div>
          )}
        </div>
        {saving && (
          <span className="flex items-center gap-1.5 h-8 text-xs text-ds-on-surface-variant">
            <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> 불러오는 중…
          </span>
        )}
        {!selected && scope && !saving && (
          <div className="min-w-0 flex-1 pt-1.5 text-13 font-semibold text-ds-on-surface">{scope.rule_name}</div>
        )}
        {selected && !saving && (
          <div className="min-w-0 flex-1 pt-1.5 text-13 text-ds-on-surface">
            <span className="font-semibold">{selected.rule_name}</span>
            <span className="ml-2 text-xs text-ds-on-surface-variant break-all">
              출발지 {selected.source || '-'} · 목적지 {selected.destination || '-'} · 서비스 {selected.service || '-'}
              {selected.application ? ` · 애플리케이션 ${selected.application}` : ''}
            </span>
          </div>
        )}
      </div>

      {policyMissing && (
        <Warning>대상 정책이 장비에서 사라졌습니다. 다시 선택해 주세요.</Warning>
      )}
      {scope && scope.unknown_tokens.length > 0 && (
        <Warning>
          확인 불가 값 {scope.unknown_tokens.length}개({scope.unknown_tokens.join(', ')}) — 이 값으로 들어온 통신은 '범위 밖'으로 분류됩니다
        </Warning>
      )}
      {scope && (scope.applications !== null || scope.app_default) && (
        <Warning>애플리케이션 조건이 있는 정책입니다 — 애플리케이션 열이 필요합니다</Warning>
      )}
    </div>
  )
}
