import { useEffect } from 'react'
import { Navigate, useLocation, useParams } from 'react-router-dom'
import { DOCS, getDoc } from '@/lib/docsRegistry'
import { DocsSidebar } from './DocsSidebar'
import { MarkdownView } from './MarkdownView'

export function DocsPage() {
  const { slug } = useParams<{ slug: string }>()
  const { hash } = useLocation()
  const doc = slug ? getDoc(slug) : undefined

  // slug가 바뀌면 맨 위로, 앵커가 있으면 해당 소제목으로
  useEffect(() => {
    if (!hash) {
      window.scrollTo({ top: 0 })
      return
    }
    const el = document.getElementById(decodeURIComponent(hash.slice(1)))
    el?.scrollIntoView({ block: 'start' })
  }, [slug, hash])

  if (!slug && DOCS.length > 0) return <Navigate to={`/docs/${DOCS[0].slug}`} replace />

  return (
    <div className="mx-auto max-w-6xl flex gap-10">
      <DocsSidebar current={doc} />
      <div className="flex-1 min-w-0 pb-24">
        {doc ? (
          <MarkdownView doc={doc} />
        ) : (
          <div className="py-16 text-center">
            <p className="text-sm font-semibold text-ds-on-surface">문서를 찾을 수 없습니다.</p>
            <p className="mt-1 text-xs text-ds-on-surface-variant">왼쪽 목록에서 문서를 선택하세요.</p>
          </div>
        )}
      </div>
    </div>
  )
}
