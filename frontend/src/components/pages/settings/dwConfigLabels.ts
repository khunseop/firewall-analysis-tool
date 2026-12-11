/** 설정 경로를 화면 이름으로 — 저장 오류 목록과 변경 이력에서 쓴다. 섹션 id는 DeletionWorkflowSettings의 앵커와 같다. */

export const DW_SECTIONS = [
  { id: 'dw-exceptions', label: '예외' },
  { id: 'dw-criteria', label: '분석 기준' },
  { id: 'dw-parsing', label: '신청 정보 인식' },
  { id: 'dw-markers', label: '장비별 판정 기준' },
  { id: 'dw-aggregation', label: '신청 정보 집계' },
  { id: 'dw-notice', label: '공지 파일' },
  { id: 'dw-files', label: '파일·엑셀' },
  { id: 'dw-history', label: '변경 이력' },
  { id: 'dw-backup', label: '백업·복구' },
] as const

const FIELD_LABELS: Record<string, string> = {
  'timeframes.recent_policy_days': '신규정책 기준',
  'analysis_criteria.unused_threshold_days': '미사용 기준',
  'policy_processing.request_parsing.gsams_3_pattern': 'GSAMS 3.0 설명 패턴',
  'policy_processing.request_parsing.gsams_1_rulename_pattern': 'GSAMS 1.0 정책명 패턴',
  'policy_processing.request_parsing.gsams_1_user_pattern': 'GSAMS 1.0 신청자 패턴',
  'policy_processing.request_parsing.gsams_1_desc_pattern': 'GSAMS 1.0 신청번호 패턴',
  'policy_processing.request_parsing.gsams_1_date_pattern': 'GSAMS 1.0 날짜 패턴',
  'policy_processing.default_email_domain': '기본 메일 도메인',
  'policy_processing.analysis_markers.paloalto.deny_standard_rule_name': 'Palo Alto 표준 거부 정책명',
  'policy_processing.analysis_markers.paloalto.infrastructure_prefixes': 'Palo Alto 특수 정책명 접두어',
  'policy_processing.analysis_markers.paloalto.infrastructure_exception_label': 'Palo Alto 인프라 정책 표기',
  'policy_processing.analysis_markers.paloalto.special_policy_label': 'Palo Alto 특수 정책 표기',
  'policy_processing.analysis_markers.secui.deny_standard_description_keyword': 'SECUI 거부 정책 키워드',
  'policy_processing.analysis_markers.secui.infrastructure_exception_label': 'SECUI 인프라 정책 표기',
  'policy_processing.aggregation.final_columns': '집계 결과 컬럼',
  'policy_processing.aggregation.column_mapping': '컬럼 이름 바꾸기',
  'policy_processing.aggregation.email_domain_map': '승인자 메일 도메인 대응',
  'policy_processing.aggregation.title_bracket_pattern': '제목 머리말 패턴',
  'columns.all': '공지 파일 컬럼',
  'columns.no_history': '이력없음 공지 컬럼',
  'columns.date_columns': '날짜 컬럼',
  translated_columns: '컬럼 한글 이름',
  'file_management.policy_version_format': '버전 표기',
  'file_management.final_version_suffix': '최종본 표기',
  'file_management.default_extension': '기본 확장자',
  'file_management.max_request_types': '신청 유형 최대 개수',
  'file_naming.request_id_prefix': '신청번호 파일 접두어',
  'file_extensions.csv': 'CSV 확장자',
  'excel_styles.header_fill_color': '머리글 배경색',
  'excel_styles.history_fill_color': '이력 행 배경색',
}

const EXCEPTION_LABELS: Record<string, string> = {
  request_ids: '신청번호 예외',
  policy_rules: '정책명 패턴 예외',
  static_list: '고정 예외 목록',
  duplicate_policies: '중복정책 예외',
}

const EXCEPTION_FIELDS: Record<string, string> = {
  id: '신청번호', name: '정책명', pattern: '패턴', start: '시작일', until: '만료일',
}

const TOP_SECTIONS: Record<string, string> = {
  exceptions: '예외',
  analysis_criteria: '분석 기준',
  timeframes: '분석 기준',
  policy_processing: '신청 정보·판정 기준',
  columns: '공지 파일',
  translated_columns: '공지 파일',
  file_management: '파일·엑셀',
  file_naming: '파일·엑셀',
  file_extensions: '파일·엑셀',
  excel_styles: '파일·엑셀',
}

export function sectionLabel(topKey: string): string {
  return TOP_SECTIONS[topKey] ?? topKey
}

export function pathLabel(path: string): string {
  if (FIELD_LABELS[path]) return FIELD_LABELS[path]
  const ex = path.match(/^exceptions\.(\w+)(?:\.(\d+)(?:\.(\w+))?)?$/)
  if (ex) {
    const [, cat, idx, field] = ex
    return [EXCEPTION_LABELS[cat] ?? cat, idx !== undefined ? `${Number(idx) + 1}행` : '', field ? EXCEPTION_FIELDS[field] ?? field : '']
      .filter(Boolean).join(' ')
  }
  // 맵·하위 키가 바뀐 경우(예: translated_columns.Rule Name) — 가장 가까운 상위 이름을 쓴다
  const parts = path.split('.')
  for (let i = parts.length - 1; i > 0; i--) {
    const parent = parts.slice(0, i).join('.')
    if (FIELD_LABELS[parent]) return `${FIELD_LABELS[parent]} › ${parts.slice(i).join('.')}`
  }
  return path
}

/** 오류 경로가 속한 섹션 앵커 — 오류 목록에서 해당 위치로 이동할 때 쓴다 */
export function sectionIdForPath(path: string): string {
  if (path.startsWith('exceptions.')) return 'dw-exceptions'
  if (path.startsWith('timeframes.') || path.startsWith('analysis_criteria.')) return 'dw-criteria'
  if (path.startsWith('policy_processing.request_parsing.')) return 'dw-parsing'
  if (path.startsWith('policy_processing.analysis_markers.')) return 'dw-markers'
  if (path.startsWith('policy_processing.aggregation.') || path === 'policy_processing.default_email_domain') return 'dw-aggregation'
  if (path.startsWith('columns.') || path.startsWith('translated_columns')) return 'dw-notice'
  return 'dw-files'
}
