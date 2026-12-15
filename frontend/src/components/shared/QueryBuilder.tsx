import { Plus, X } from 'lucide-react'
import {
  QB_FIELDS, OP_LABELS, OP_DESCRIPTIONS, generateId, getFieldDef, findInvalidIpTokens, findInvalidServiceTokens,
  newCondition, groupInnerJoin, treeOuterJoin, operatorNeedsValue, ANY_NAME_FIELD,
  type FilterTree, type ConditionWithJoin, type OperatorKey,
} from './queryBuilderModel'

// ─── 조인 토글 버튼 ───────────────────────────────────────────────────────────

function JoinToggle({ value, onToggle, title }: { value: 'AND' | 'OR'; onToggle: () => void; title?: string }) {
  return (
    <button
      onClick={onToggle}
      title={title}
      className={`text-11 font-bold px-2 py-0.5 rounded border transition-colors ${
        value === 'OR'
          ? 'bg-ds-tertiary/10 text-ds-tertiary border-ds-tertiary/30 hover:bg-ds-tertiary/20'
          : 'bg-ds-surface-container text-ds-on-surface-variant border-ds-outline-variant/20 hover:border-ds-tertiary/30 hover:text-ds-tertiary'
      }`}
    >
      {value}
    </button>
  )
}

// ─── 컴포넌트 ─────────────────────────────────────────────────────────────────

interface QueryBuilderProps {
  tree: FilterTree
  onTreeChange: (tree: FilterTree) => void
  /** 값 입력칸에서 Enter를 누르면 호출 — 보통 검색 실행 */
  onSubmit?: () => void
}

export function QueryBuilder({ tree, onTreeChange, onSubmit }: QueryBuilderProps) {
  const addCondition = (groupIdx: number) => {
    onTreeChange(tree.map((g, i) => i !== groupIdx ? g : {
      ...g,
      conditions: [...g.conditions, newCondition(QB_FIELDS[0].key, groupInnerJoin(g))],
    }))
  }

  const removeCondition = (groupIdx: number, condIdx: number) => {
    const group = tree[groupIdx]
    const newConds = group.conditions.filter((_, i) => i !== condIdx)
    if (newConds.length === 0) {
      onTreeChange(tree.filter((_, i) => i !== groupIdx))
      return
    }
    onTreeChange(tree.map((g, i) => i !== groupIdx ? g : { ...g, conditions: newConds }))
  }

  const updateCondition = (groupIdx: number, condIdx: number, patch: Partial<ConditionWithJoin>) => {
    onTreeChange(tree.map((g, i) => i !== groupIdx ? g : {
      ...g,
      conditions: g.conditions.map((c, j) => {
        if (j !== condIdx) return c
        if (patch.field && patch.field !== c.field) return newCondition(patch.field, c.joinOperator)
        return { ...c, ...patch }
      }),
    }))
  }

  const addExactWithinCondition = (groupIdx: number, condIdx: number) => {
    onTreeChange(tree.map((g, i) => {
      if (i !== groupIdx) return g
      const cond = g.conditions[condIdx]
      const withinCond: ConditionWithJoin = { ...cond, operator: 'only_within', negate: false, joinOperator: 'AND' }
      const conditions: ConditionWithJoin[] = g.conditions.map(c => ({ ...c, joinOperator: 'AND' }))
      conditions.splice(condIdx + 1, 0, withinCond)
      return { ...g, conditions }
    }))
  }

  // IP·서비스 조건에서 any 정책을 빼는 조건: 같은 방향의 객체명이 'any'인 정책 제외
  const addExcludeAnyCondition = (groupIdx: number, condIdx: number) => {
    onTreeChange(tree.map((g, i) => {
      if (i !== groupIdx) return g
      const field = ANY_NAME_FIELD[g.conditions[condIdx].field]
      const anyCond: ConditionWithJoin = { field, operator: 'equals', value: 'any', negate: true, joinOperator: 'AND' }
      const conditions: ConditionWithJoin[] = g.conditions.map(c => ({ ...c, joinOperator: 'AND' }))
      conditions.splice(condIdx + 1, 0, anyCond)
      return { ...g, conditions }
    }))
  }

  // 한 그룹 안의 연결은 모두 같다 — 하나를 바꾸면 그룹 전체가 바뀐다
  const toggleGroupInnerJoin = (groupIdx: number) => {
    onTreeChange(tree.map((g, i) => {
      if (i !== groupIdx) return g
      const join = groupInnerJoin(g) === 'AND' ? 'OR' : 'AND'
      return { ...g, conditions: g.conditions.map(c => ({ ...c, joinOperator: join })) }
    }))
  }

  // 그룹 사이 연결도 모두 같다
  const toggleOuterJoin = () => {
    const join = treeOuterJoin(tree) === 'AND' ? 'OR' : 'AND'
    onTreeChange(tree.map(g => ({ ...g, joinOperator: join })))
  }

  const addGroup = () => {
    onTreeChange([...tree, {
      id: generateId(),
      joinOperator: treeOuterJoin(tree),
      conditions: [newCondition(QB_FIELDS[0].key)],
    }])
  }

  const removeGroup = (groupIdx: number) => {
    onTreeChange(tree.filter((_, i) => i !== groupIdx))
  }

  const multiGroup = tree.length > 1

  return (
    <div className="space-y-1">
      {tree.map((group, groupIdx) => {
        const multiCond = group.conditions.length > 1
        return (
          <div key={group.id}>
            {/* 그룹 간 연결자 (첫 그룹 제외) */}
            {groupIdx > 0 && (
              <div className="flex items-center gap-2 my-1 pl-2">
                <div className="w-3 h-px bg-ds-outline-variant/30" />
                <JoinToggle value={treeOuterJoin(tree)} onToggle={toggleOuterJoin} title="그룹 사이 연결은 모두 같습니다 — 누르면 전체가 바뀝니다" />
                <div className="flex-1 h-px bg-ds-outline-variant/30" />
              </div>
            )}

            {/* 그룹 컨테이너 */}
            <div className={`space-y-1.5 ${multiGroup ? 'pl-3 border-l-2 border-ds-tertiary/20' : ''}`}>
              {group.conditions.map((cond, condIdx) => {
                const def = getFieldDef(cond.field)
                const isIpField = cond.field === 'src_ip' || cond.field === 'dst_ip'
                const isServiceField = cond.field === 'service'
                const invalidTokens = isIpField ? findInvalidIpTokens(cond.value)
                  : isServiceField ? findInvalidServiceTokens(cond.value) : []
                const showExactHint = (isIpField || isServiceField) && cond.operator === 'equals' && !cond.negate
                  && cond.value.trim() !== '' && (group.conditions.length === 1 || groupInnerJoin(group) === 'AND')
                const showAnyHint = (isIpField || isServiceField) && (cond.operator === 'overlaps' || cond.operator === 'covers')
                  && !cond.negate && cond.value.trim() !== ''
                  && (group.conditions.length === 1 || groupInnerJoin(group) === 'AND')
                  && !group.conditions.some(c => c.field === ANY_NAME_FIELD[cond.field] && c.operator === 'equals'
                    && c.negate && c.value.trim().toLowerCase() === 'any')
                const needsValue = operatorNeedsValue(cond.operator)
                return (
                  <div key={condIdx}>
                    {/* 조건 행 */}
                    <div className="flex items-center gap-2">
                      {def.negatable ? (
                        <button
                          onClick={() => updateCondition(groupIdx, condIdx, { negate: !cond.negate })}
                          aria-pressed={!!cond.negate}
                          title="제외: 이 조건에 맞는 정책을 결과에서 뺍니다"
                          className={`shrink-0 w-11 text-11 font-semibold py-1.5 rounded border transition-colors ${
                            cond.negate
                              ? 'bg-ds-error/10 text-ds-error border-ds-error/30'
                              : 'bg-white text-ds-on-surface-muted border-ds-outline-variant/25 hover:text-ds-error'
                          }`}
                        >
                          제외
                        </button>
                      ) : (
                        <span className="shrink-0 w-11" />
                      )}
                      <select
                        value={cond.field}
                        onChange={e => updateCondition(groupIdx, condIdx, { field: e.target.value })}
                        className="shrink-0 bg-white border border-ds-outline-variant/25 rounded text-xs px-2 py-1.5 focus:outline-none focus:border-ds-tertiary focus:ring-1 focus:ring-ds-tertiary"
                      >
                        {QB_FIELDS.map(f => (
                          <option key={f.key} value={f.key}>{f.label}</option>
                        ))}
                      </select>

                      <select
                        value={cond.operator}
                        onChange={e => updateCondition(groupIdx, condIdx, { operator: e.target.value as OperatorKey })}
                        title={OP_DESCRIPTIONS[cond.operator]}
                        className="shrink-0 w-24 bg-white border border-ds-outline-variant/25 rounded text-xs px-2 py-1.5 focus:outline-none focus:border-ds-tertiary focus:ring-1 focus:ring-ds-tertiary"
                      >
                        {def.operators.map(op => (
                          <option key={op} value={op} title={OP_DESCRIPTIONS[op]}>{OP_LABELS[op]}</option>
                        ))}
                      </select>

                      <div className="flex-1">
                        {!needsValue ? (
                          <div className="text-xs text-ds-on-surface-variant px-2 py-1.5">{OP_DESCRIPTIONS[cond.operator]}</div>
                        ) : def.type === 'select' ? (
                          <select
                            value={cond.value}
                            onChange={e => updateCondition(groupIdx, condIdx, { value: e.target.value })}
                            className="w-full bg-white border border-ds-outline-variant/25 rounded text-xs px-2 py-1.5 focus:outline-none focus:border-ds-tertiary focus:ring-1 focus:ring-ds-tertiary"
                          >
                            {def.options!.map(o => (
                              <option key={o.value} value={o.value}>{o.label}</option>
                            ))}
                          </select>
                        ) : (
                          <input
                            type={def.type === 'date' ? 'date' : 'text'}
                            value={cond.value}
                            onChange={e => updateCondition(groupIdx, condIdx, { value: e.target.value })}
                            onKeyDown={e => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) onSubmit?.() }}
                            aria-label={`${getFieldDef(cond.field).label} 값`}
                            placeholder={def.placeholder ?? '값 입력'}
                            className={`w-full bg-white border rounded text-xs px-2 py-1.5 font-mono focus:outline-none focus:ring-1 ${
                              invalidTokens.length > 0
                                ? 'border-ds-error focus:border-ds-error focus:ring-ds-error'
                                : 'border-ds-outline-variant/25 focus:border-ds-tertiary focus:ring-ds-tertiary'
                            }`}
                          />
                        )}
                        {invalidTokens.length > 0 && (
                          <div className="text-11 text-ds-error mt-0.5">
                            {isIpField
                              ? `IP/CIDR 형식이 올바르지 않습니다: ${invalidTokens.join(', ')}`
                              : `포트 형식이 아닙니다(이름은 '서비스 객체명'으로 찾으세요): ${invalidTokens.join(', ')}`}
                          </div>
                        )}
                        {invalidTokens.length === 0 && showExactHint && (
                          <div className="text-11 text-ds-on-surface-variant mt-0.5">
                            다른 {isIpField ? '대역' : '포트'}이 섞여 있어도 매칭됩니다.{' '}
                            <button
                              onClick={() => addExactWithinCondition(groupIdx, condIdx)}
                              className="text-ds-tertiary hover:underline font-semibold"
                            >
                              정확히 이것만 쓰는 정책 보기
                            </button>
                          </div>
                        )}
                        {invalidTokens.length === 0 && showAnyHint && (
                          <div className="text-11 text-ds-on-surface-variant mt-0.5">
                            {cond.field === 'src_ip' ? '출발지' : cond.field === 'dst_ip' ? '목적지' : '서비스'}에 any 객체가 있는 정책도 함께 나옵니다.{' '}
                            <button
                              onClick={() => addExcludeAnyCondition(groupIdx, condIdx)}
                              className="text-ds-tertiary hover:underline font-semibold"
                            >
                              any 객체 제외
                            </button>
                          </div>
                        )}
                      </div>

                      <button
                        onClick={() => removeCondition(groupIdx, condIdx)}
                        aria-label="조건 삭제"
                        className="shrink-0 p-1.5 rounded hover:bg-ds-error/10 text-ds-on-surface-variant hover:text-ds-error transition-colors"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    </div>

                    {/* 조건 간 연결자 (마지막 조건 제외) */}
                    {multiCond && condIdx < group.conditions.length - 1 && (
                      <div className="flex items-center gap-2 my-0.5 ml-1">
                        <JoinToggle value={groupInnerJoin(group)} onToggle={() => toggleGroupInnerJoin(groupIdx)} title="그룹 안의 연결은 모두 같습니다 — 섞으려면 그룹을 나누세요" />
                      </div>
                    )}
                  </div>
                )
              })}

              {/* 그룹 하단: 조건 추가 + 그룹 삭제 */}
              <div className="flex items-center gap-3 mt-0.5">
                <button
                  onClick={() => addCondition(groupIdx)}
                  className="flex items-center gap-1.5 text-xs font-semibold text-ds-tertiary hover:text-ds-tertiary/80 transition-colors"
                >
                  <Plus className="w-3.5 h-3.5" />
                  조건 추가
                </button>
                {multiGroup && (
                  <button
                    onClick={() => removeGroup(groupIdx)}
                    className="flex items-center gap-1 text-11 text-ds-on-surface-variant hover:text-ds-error transition-colors"
                  >
                    <X className="w-3 h-3" />
                    그룹 삭제
                  </button>
                )}
              </div>
            </div>
          </div>
        )
      })}

      {/* 전체 하단: 그룹 추가 */}
      <div className="flex items-center gap-4 pt-1">
        {tree.length === 0 && (
          <button
            onClick={addGroup}
            className="flex items-center gap-1.5 text-xs font-semibold text-ds-tertiary hover:text-ds-tertiary/80 transition-colors"
          >
            <Plus className="w-3.5 h-3.5" />
            조건 추가
          </button>
        )}
        <button
          onClick={addGroup}
          className="flex items-center gap-1.5 text-xs font-semibold text-ds-on-surface-variant hover:text-ds-tertiary transition-colors"
        >
          <Plus className="w-3.5 h-3.5" />
          그룹 추가
        </button>
      </div>
    </div>
  )
}
