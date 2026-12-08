/**
 * 앱 내 사용자 가이드 문서 레지스트리 — src/docs/**\/*.md 를 빌드 시 번들에 포함하고
 * 목록·slug·소제목·검색을 계산한다. (src/docs/site/ 는 사내 전용 문서)
 */

export interface DocHeading { id: string; text: string }

export interface DocEntry {
  slug: string
  title: string
  group: 'guide' | 'site'
  path: string
  body: string
  headings: DocHeading[]
}

const DOC_DIR = '../docs/'

const rawDocs = import.meta.glob('../docs/**/*.md', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
const imageUrls = import.meta.glob('../docs/**/*.png', { import: 'default', eager: true }) as Record<string, string>

/** 소제목 텍스트 → 앵커 id. 목차와 본문 헤딩이 반드시 이 함수 하나를 공유한다. */
export function headingId(text: string): string {
  return text.trim().toLowerCase().replace(/\s+/g, '-').replace(/[^\p{L}\p{N}-]/gu, '')
}

/** 코드블록 밖의 `## ` 줄 번호와 텍스트 */
function scanHeadings(body: string): { line: number; text: string }[] {
  const out: { line: number; text: string }[] = []
  let inCode = false
  body.split('\n').forEach((line, i) => {
    if (line.trimStart().startsWith('```')) { inCode = !inCode; return }
    if (!inCode && line.startsWith('## ')) out.push({ line: i, text: line.slice(3).trim() })
  })
  return out
}

function toEntry(path: string, body: string): DocEntry {
  const rel = path.slice(DOC_DIR.length) // 예: 'site/01-secui.md'
  const isSite = rel.startsWith('site/')
  const base = rel.split('/').pop()!.replace(/\.md$/, '').replace(/^\d+-/, '')
  const slug = isSite ? `site-${base}` : base
  const titleLine = body.split('\n').find((l) => l.startsWith('# '))
  return {
    slug,
    title: titleLine ? titleLine.slice(2).trim() : slug,
    group: isSite ? 'site' : 'guide',
    path: rel,
    body,
    headings: scanHeadings(body).map(({ text }) => ({ id: headingId(text), text })),
  }
}

export const DOCS: DocEntry[] = Object.entries(rawDocs)
  .filter(([path]) => !path.includes('/images/'))
  .map(([path, body]) => toEntry(path, body))
  .sort((a, b) => (a.group === b.group ? a.path.localeCompare(b.path) : a.group === 'guide' ? -1 : 1))

export function getDoc(slug: string): DocEntry | undefined {
  return DOCS.find((d) => d.slug === slug)
}

/** 문서 기준 상대경로 이미지(src)를 번들 URL로 해석. 못 찾으면 undefined. */
export function resolveDocImage(docPath: string, src: string): string | undefined {
  const parts = docPath.split('/').slice(0, -1)
  for (const seg of src.split('/')) {
    if (seg === '..') parts.pop()
    else if (seg && seg !== '.') parts.push(seg)
  }
  return imageUrls[DOC_DIR + parts.join('/')]
}

export interface DocSearchHit { doc: DocEntry; heading?: DocHeading; snippet: string }

/** 전체 문서 본문 부분 문자열 검색(대소문자 무시). 문서당 최대 3건. */
export function searchDocs(query: string): DocSearchHit[] {
  const q = query.trim().toLowerCase()
  if (!q) return []
  const hits: DocSearchHit[] = []
  for (const doc of DOCS) {
    const lines = doc.body.split('\n')
    const heads = scanHeadings(doc.body)
    let count = 0
    for (let i = 0; i < lines.length && count < 3; i++) {
      const lower = lines[i].toLowerCase()
      const at = lower.indexOf(q)
      if (at < 0) continue
      const h = [...heads].reverse().find((x) => x.line <= i)
      const start = Math.max(0, at - 40)
      const snippet = (start > 0 ? '…' : '') + lines[i].slice(start, at + q.length + 40).replace(/^#+\s*/, '')
      hits.push({ doc, heading: h ? { id: headingId(h.text), text: h.text } : undefined, snippet })
      count++
    }
  }
  return hits
}
