import { Link } from 'react-router-dom'
import { CircleHelp } from 'lucide-react'
import { cn } from '@/lib/utils'

/**
 * 공통 페이지 헤더 — 페이지마다 제각각 복붙되던 타이틀/설명/액션 레이아웃을 표준화한다.
 */
export function PageHeader({
  title,
  description,
  actions,
  className,
  docSlug,
}: {
  title: React.ReactNode
  description?: React.ReactNode
  actions?: React.ReactNode
  className?: string
  /** 도움말 문서 slug (`/docs/{slug}`, `#앵커` 포함 가능) — 주면 제목 옆에 ? 링크 표시 */
  docSlug?: string
}) {
  return (
    <div className={cn('flex items-center justify-between shrink-0 gap-4', className)}>
      <div>
        <h1 className="flex items-center gap-1.5 text-xl font-semibold tracking-tight text-ds-on-surface">
          {title}
          {docSlug && (
            <Link
              to={`/docs/${docSlug}`}
              aria-label="도움말"
              title="이 화면 도움말"
              className="text-ds-on-surface-variant/60 hover:text-ds-tertiary transition-colors"
            >
              <CircleHelp className="w-4 h-4" />
            </Link>
          )}
        </h1>
        {description && <p className="text-13 text-ds-on-surface-variant mt-0.5">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
    </div>
  )
}
