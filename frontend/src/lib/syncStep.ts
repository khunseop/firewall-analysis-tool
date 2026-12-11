/**
 * 동기화 실패 시 장비에 남은 단계 문구(예: '정책 수집 중 실패: API 요청 시간 초과').
 * 예전 버전은 실패하면 단계를 'Failed'로 덮어써 정보가 없으므로 그 값은 없는 것으로 본다.
 */
export function syncFailureDetail(step: string | null | undefined): string | null {
  const s = step?.trim()
  if (!s || s === 'Failed') return null
  return s
}
