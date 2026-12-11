import axios from 'axios'
import { useAuthStore } from '@/store/authStore'

export const apiClient = axios.create({
  baseURL: '/api/v1',
  headers: { 'Content-Type': 'application/json' },
})

apiClient.interceptors.request.use((config) => {
  const token = useAuthStore.getState().token
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

apiClient.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401) {
      useAuthStore.getState().logout()
      window.location.href = '/login'
    }
    const detail = err.response?.data?.detail ?? err.response?.data?.msg ?? err.message ?? 'Request failed'
    return Promise.reject(new ApiError(detail, err.response?.status))
  }
)

/** 서버 오류. detail이 문자열이 아니면(예: 설정 검증 422 `{message, errors}`) 원본을 `detail`에 그대로 둔다. */
export class ApiError extends Error {
  readonly detail: unknown
  readonly status?: number
  constructor(detail: unknown, status?: number) {
    const message = typeof detail === 'string'
      ? detail
      : (detail as { message?: unknown } | null)?.message
    super(typeof message === 'string' ? message : 'Request failed')
    this.detail = detail
    this.status = status
  }
}

/** Content-Disposition에서 서버가 정한 파일명을 꺼낸다. 한글 파일명은 filename*(UTF-8)에만 온전히
 *  들어 있으므로(filename="..."은 ASCII로 깎인 값일 수 있음) filename*를 먼저 본다. 없으면 fallback. */
export function filenameFromDisposition(header: string | null | undefined, fallback: string): string {
  if (!header) return fallback
  const star = header.match(/filename\*\s*=\s*UTF-8''([^;]+)/i)
  if (star) {
    try { return decodeURIComponent(star[1].trim().replace(/^"|"$/g, '')) } catch { /* 잘못된 인코딩이면 아래로 */ }
  }
  const plain = header.match(/filename\s*=\s*(?:"([^"]+)"|([^;]+))/i)
  return (plain?.[1] ?? plain?.[2])?.trim() || fallback
}

/** Blob을 브라우저 파일 다운로드로 저장 (blob → a.click 패턴 공통화) */
export function saveBlob(blob: Blob, filename: string): void {
  const objectUrl = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = objectUrl
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(objectUrl)
}

export async function downloadBlob(url: string, defaultFilename: string): Promise<void> {
  const token = useAuthStore.getState().token
  const res = await fetch(url, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    let detail = 'Download failed'
    try {
      const data = await res.json()
      detail = data.detail || data.msg || detail
    } catch { /* 응답 본문이 JSON이 아니면 기본 메시지 사용 */ }
    throw new Error(detail)
  }
  saveBlob(await res.blob(), filenameFromDisposition(res.headers.get('content-disposition'), defaultFilename))
}

export async function downloadBlobPost(
  url: string,
  body: object,
  /** 서버가 Content-Disposition으로 파일명을 주지 않을 때만 쓰인다 */
  defaultFilename: string,
  timeoutMs = 660_000,
): Promise<void> {
  const token = useAuthStore.getState().token
  const controller = new AbortController()
  const timerId = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const res = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(body),
      signal: controller.signal,
    })
    if (!res.ok) {
      let detail = 'Download failed'
      try {
        const data = await res.json()
        detail = data.detail || data.msg || detail
      } catch { /* 응답 본문이 JSON이 아니면 기본 메시지 사용 */ }
      throw new Error(detail)
    }
    saveBlob(await res.blob(), filenameFromDisposition(res.headers.get('content-disposition'), defaultFilename))
  } finally {
    clearTimeout(timerId)
  }
}
