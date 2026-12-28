import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, Loader2, Search, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { queryKeys } from '@/api/queryKeys'
import { searchWidePolicyPolicies, type WidePolicyPolicy } from '@/api/widePolicy'

interface Props {
  projectId: number
  targetId: number | undefined
  /** 대상 정책 이름 — 검색 기본값 `<rule>_Analysis`에 쓴다 */
  targetName: string | undefined
  /** 대상 정책의 NGF 정책 ID — 예전 분석정책 이름 `<정책 ID>_Analysis`도 기본 검색에 넣는다 */
  targetRuleId?: string
  existing: WidePolicyPolicy[]
  missing: boolean
  saving: boolean
  disabled: boolean
  onChange: (ids: number[]) => void
}

/** 증분 분석: 이전 분석으로 만들어 장비에 반영한 정책을 고른다(선택 사항) */
export function ExistingStep({ projectId, targetId, targetName, targetRuleId, existing, missing, saving, disabled, onChange }: Props) {
  const [text, setText] = useState('')
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  // 백엔드 builder.sanitize_rule_name과 같은 규칙(공백 → _, 허용 문자 밖 → -)으로 분석정책 이름 앞부분을 만든다
  const prefix = (name: string) => `${name.replace(/ /g, '_').replace(/[^A-Za-z0-9_.-]/g, '-')}_Analysis`
  const defaultQ = targetName ? prefix(targetName) : ''
  // NGF 정책명 파싱이 바뀌기 전 분석정책은 정책 ID로 이름이 지어졌다(예: 1001_Analysis_A)
  const legacyQ = targetRuleId && targetRuleId !== targetName ? prefix(targetRuleId) : ''

  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 300)
    return () => clearTimeout(t)
  }, [text])

  const query = q || defaultQ
  const alt = q ? '' : legacyQ
  const { data: found = [], isFetching } = useQuery({
    queryKey: queryKeys.widePolicyPolicies(projectId, alt ? `${query}|${alt}` : query),
    queryFn: () => searchWidePolicyPolicies(projectId, query, alt),
    enabled: open,
  })
  const chosen = new Set(existing.map((p) => p.id))
  const options = found.filter((p) => p.id !== targetId && !chosen.has(p.id))
  const ids = existing.map((p) => p.id)
  const busy = disabled || saving

  return (
    <div className="space-y-2">
      <p className="text-xs text-ds-on-surface-variant">
        이전 분석으로 만든 정책이 장비에 반영돼 있으면 골라 주세요. 추가 로그 중 이미 허용되는 통신은 빼고,
        서비스·목적지가 같은 정책에는 출발지만 더하는 수정안을, 나머지로만 신규 정책을 만듭니다. 비워 두면 일반 분석입니다.
      </p>
      <div className="flex items-start gap-2 flex-wrap">
        <div className="relative w-72">
          <Search className="absolute left-2.5 top-2 w-4 h-4 text-ds-on-surface-muted" aria-hidden="true" />
          <Input
            value={text}
            onChange={(e) => { setText(e.target.value); setOpen(true) }}
            onFocus={() => setOpen(true)}
            onBlur={() => setTimeout(() => setOpen(false), 150)}
            placeholder={defaultQ || '정책 이름으로 검색'}
            disabled={busy}
            className="pl-8"
            aria-label="기존 분석정책 검색"
          />
          {open && (
            <div className="absolute z-20 mt-1 w-[32rem] max-h-72 overflow-auto rounded-lg border border-ds-outline-variant/30 bg-white shadow-lg">
              {isFetching && found.length === 0 ? (
                <p className="px-3 py-2 text-xs text-ds-on-surface-variant">찾는 중…</p>
              ) : options.length === 0 ? (
                <p className="px-3 py-2 text-xs text-ds-on-surface-variant">
                  {found.length > 0
                    ? '더 고를 정책이 없습니다.'
                    : `장비 정책 중 '${alt ? `${query}' 또는 '${alt}` : query}'(으)로 찾은 허용 정책이 없습니다. 분석정책을 장비에 넣고 동기화했는지 확인하거나 다른 이름으로 검색하세요.`}
                </p>
              ) : (
                <>
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => { setOpen(false); onChange([...ids, ...options.map((p) => p.id)]) }}
                    className="block w-full text-left px-3 py-1.5 text-xs font-semibold text-ds-tertiary hover:bg-ds-surface-container-low"
                  >
                    검색 결과 {options.length}개 모두 추가
                  </button>
                  {options.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => onChange([...ids, p.id])}
                      className="block w-full text-left px-3 py-1.5 hover:bg-ds-surface-container-low"
                    >
                      <span className="text-13 text-ds-on-surface">{p.rule_name}</span>
                      <span className="ml-2 text-11 text-ds-on-surface-muted">
                        순번 {p.seq ?? '-'} · 출발지 {p.source || '-'} · 목적지 {p.destination || '-'} · 서비스 {p.service || '-'}
                      </span>
                    </button>
                  ))}
                </>
              )}
            </div>
          )}
        </div>
        {saving && (
          <span className="flex items-center gap-1.5 h-8 text-xs text-ds-on-surface-variant">
            <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> 저장 중…
          </span>
        )}
        {existing.length > 0 && !saving && (
          <Button variant="outline" onClick={() => onChange([])} disabled={busy}>
            모두 빼기
          </Button>
        )}
      </div>

      {existing.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {existing.map((p) => (
            <li key={p.id} className="flex h-6 items-center gap-1 rounded-full bg-ds-surface-container px-2 text-xs text-ds-on-surface">
              {p.rule_name}
              <button
                type="button"
                onClick={() => onChange(ids.filter((id) => id !== p.id))}
                disabled={busy}
                aria-label={`${p.rule_name} 빼기`}
                className="text-ds-on-surface-muted hover:text-ds-on-surface"
              >
                <X className="w-3 h-3" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {existing.length === 0 && !missing && (
        <p className="text-11 text-ds-on-surface-muted">선택 안 함 — 일반 분석</p>
      )}
      {missing && (
        <p className="flex items-start gap-1.5 text-xs text-status-warn">
          <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />
          <span>선택했던 기존 분석정책 중 장비에서 사라진 것이 있습니다. 목록을 다시 저장해 주세요(분석 실행이 실패합니다).</span>
        </p>
      )}
    </div>
  )
}
