import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Search } from 'lucide-react'
import { DOCS, searchDocs, type DocEntry } from '@/lib/docsRegistry'
import { cn } from '@/lib/utils'

const GROUPS: { key: DocEntry['group']; label: string }[] = [
  { key: 'guide', label: '가이드' },
  { key: 'site', label: '사내 운영' },
]

export function DocsSidebar({ current }: { current?: DocEntry }) {
  const [query, setQuery] = useState('')
  const hits = useMemo(() => searchDocs(query), [query])

  return (
    <nav className="w-60 shrink-0 sticky top-[4.25rem] max-h-[calc(100vh-5rem)] overflow-y-auto pr-2 space-y-4">
      <div className="relative">
        <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-ds-on-surface-variant" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="문서 검색"
          aria-label="문서 검색"
          className="w-full bg-white border border-ds-outline-variant/25 rounded text-xs pl-7 pr-2 py-1.5 focus:outline-none focus:border-ds-tertiary focus:ring-1 focus:ring-ds-tertiary"
        />
      </div>

      {query.trim() ? (
        <ul className="space-y-1">
          {hits.length === 0 && <li className="text-xs text-ds-on-surface-variant px-2">검색 결과가 없습니다.</li>}
          {hits.map((h, i) => (
            <li key={i}>
              <Link
                to={`/docs/${h.doc.slug}${h.heading ? `#${h.heading.id}` : ''}`}
                className="block rounded px-2 py-1.5 hover:bg-ds-surface-container"
              >
                <span className="block text-xs font-semibold text-ds-on-surface">
                  {h.doc.title}{h.heading && <span className="font-normal text-ds-on-surface-variant"> › {h.heading.text}</span>}
                </span>
                <span className="block text-11 text-ds-on-surface-variant truncate">{h.snippet}</span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        GROUPS.map((g) => {
          const docs = DOCS.filter((d) => d.group === g.key)
          if (docs.length === 0) return null
          return (
            <div key={g.key}>
              <p className="px-2 mb-1 text-11 font-bold uppercase tracking-wide text-ds-on-surface-variant">{g.label}</p>
              <ul className="space-y-0.5">
                {docs.map((d) => {
                  const active = d.slug === current?.slug
                  return (
                    <li key={d.slug}>
                      <Link
                        to={`/docs/${d.slug}`}
                        className={cn(
                          'block rounded px-2 py-1 text-13',
                          active ? 'bg-ds-tertiary/10 text-ds-tertiary font-semibold' : 'text-ds-on-surface hover:bg-ds-surface-container',
                        )}
                      >
                        {d.title}
                      </Link>
                      {active && d.headings.length > 0 && (
                        <ul className="ml-3 my-1 border-l border-ds-outline-variant/30">
                          {d.headings.map((h) => (
                            <li key={h.id}>
                              <Link
                                to={`/docs/${d.slug}#${h.id}`}
                                className="block pl-2.5 py-0.5 text-xs text-ds-on-surface-variant hover:text-ds-tertiary"
                              >
                                {h.text}
                              </Link>
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  )
                })}
              </ul>
            </div>
          )
        })
      )}
    </nav>
  )
}
