import { Children, isValidElement, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { headingId, resolveDocImage, type DocEntry } from '@/lib/docsRegistry'

function textOf(node: ReactNode): string {
  return Children.toArray(node)
    .map((c) => (typeof c === 'string' || typeof c === 'number' ? String(c) : isValidElement<{ children?: ReactNode }>(c) ? textOf(c.props.children) : ''))
    .join('')
}

function buildComponents(doc: DocEntry): Components {
  return {
    h1: ({ children }) => <h1 className="text-2xl font-semibold tracking-tight text-ds-on-surface mb-2">{children}</h1>,
    h2: ({ children }) => (
      <h2 id={headingId(textOf(children))} className="scroll-mt-20 text-lg font-semibold text-ds-on-surface mt-10 mb-3 pb-1.5 border-b border-ds-outline-variant/20">
        {children}
      </h2>
    ),
    h3: ({ children }) => (
      <h3 id={headingId(textOf(children))} className="scroll-mt-20 text-base font-semibold text-ds-on-surface mt-6 mb-2">{children}</h3>
    ),
    p: ({ children }) => <p className="text-sm leading-relaxed text-ds-on-surface my-2.5">{children}</p>,
    ul: ({ children }) => <ul className="list-disc pl-5 my-2.5 space-y-1 text-sm leading-relaxed">{children}</ul>,
    ol: ({ children }) => <ol className="list-decimal pl-5 my-2.5 space-y-1 text-sm leading-relaxed">{children}</ol>,
    blockquote: ({ children }) => (
      <blockquote className="my-3 border-l-4 border-ds-tertiary/50 bg-ds-tertiary/5 rounded-r px-4 py-1 text-ds-on-surface">{children}</blockquote>
    ),
    code: ({ className, children }) =>
      className ? (
        <code className={className}>{children}</code>
      ) : (
        <code className="font-mono text-[0.85em] bg-ds-surface-container px-1 py-0.5 rounded">{children}</code>
      ),
    pre: ({ children }) => (
      <pre className="my-3 overflow-x-auto rounded-lg bg-ds-surface-container p-3 font-mono text-xs leading-relaxed">{children}</pre>
    ),
    table: ({ children }) => (
      <div className="my-3 overflow-x-auto">
        <table className="w-full border-collapse text-13">{children}</table>
      </div>
    ),
    th: ({ children }) => (
      <th className="border border-ds-outline-variant/30 bg-ds-surface-container px-2.5 py-1.5 text-left font-semibold">{children}</th>
    ),
    td: ({ children }) => <td className="border border-ds-outline-variant/30 px-2.5 py-1.5 align-top">{children}</td>,
    a: ({ href, children }) =>
      href?.startsWith('/') ? (
        <Link to={href} className="text-ds-tertiary hover:underline">{children}</Link>
      ) : href?.startsWith('#') ? (
        <a href={href} className="text-ds-tertiary hover:underline">{children}</a>
      ) : (
        <a href={href} target="_blank" rel="noreferrer" className="text-ds-tertiary hover:underline">{children}</a>
      ),
    img: ({ src, alt }) => {
      const url = typeof src === 'string' ? resolveDocImage(doc.path, src) : undefined
      if (!url) return <span className="text-xs text-ds-on-surface-variant italic">[이미지: {alt}]</span>
      return (
        <img src={url} alt={alt ?? ''} loading="lazy" className="my-3 max-w-full rounded-lg border border-ds-outline-variant/30 shadow-sm" />
      )
    },
  }
}

export function MarkdownView({ doc }: { doc: DocEntry }) {
  return (
    <article className="max-w-3xl">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={buildComponents(doc)}>
        {doc.body}
      </ReactMarkdown>
    </article>
  )
}
