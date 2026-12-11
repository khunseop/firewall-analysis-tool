import { createContext } from 'react'
import type { DwConfig } from '@/api/settings'

/** 삭제 워크플로우 설정 화면 — 설정 경로로 값을 읽고 쓰는 도구와 폼 컨텍스트 */

export function getPath(cfg: unknown, path: string): unknown {
  let cur: unknown = cfg
  for (const key of path.split('.')) {
    if (cur === null || typeof cur !== 'object') return undefined
    cur = (cur as Record<string, unknown>)[key]
  }
  return cur
}

export function setPath(cfg: DwConfig, path: string, value: unknown): DwConfig {
  const [head, ...rest] = path.split('.')
  if (rest.length === 0) return { ...cfg, [head]: value }
  const child = cfg[head]
  const childObj = child && typeof child === 'object' && !Array.isArray(child) ? child as DwConfig : {}
  return { ...cfg, [head]: setPath(childObj, rest.join('.'), value) }
}

export const fieldId = (path: string) => `dw-field-${path.replace(/\./g, '-')}`

export interface DwForm {
  get: (path: string) => unknown
  set: (path: string, value: unknown) => void
  /** 서버 검증 오류 (경로 → 문구) */
  errors: Record<string, string>
  /** 화면에서만 잡히는 오류(맵의 중복 키 등)를 경로별로 알린다. null이면 해제 */
  reportLocalError: (path: string, message: string | null) => void
}

export const DwFormContext = createContext<DwForm | null>(null)
