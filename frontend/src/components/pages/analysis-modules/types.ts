import type { ComponentType, ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import type { ColDef, RowStyle, RowClassParams } from '@ag-grid-community/core'
import type { StartAnalysisParams } from '@/api/analysis'

/** "새 분석 실행" 다이얼로그의 파라미터 폼이 공유하는 상태 컨텍스트. */
export interface QuickModuleParamsContext {
  deviceId: number | null
  values: Record<string, unknown>
  setValue: (key: string, value: unknown) => void
}

/** 결과 상단 모듈 전용 패널의 props. onFilteredChange로 행을 넘기면 결과 표·Excel이 그 행만 보여주고, null이면 전체. */
export interface ResultPanelProps {
  results: Record<string, unknown>[]
  device?: { name: string; vendor: string; multi_vsys?: string | null }
  onFilteredChange: (rows: Record<string, unknown>[] | null) => void
}

/** 장비+파라미터 선택 → 실행 → 그리드 결과 하나를 보는 단발성 분석 모듈. */
export interface QuickAnalysisModule {
  kind: 'quick'
  type: string
  label: string
  icon: LucideIcon
  description: string
  /** 기본 파라미터(장비 선택) 외 이 모듈만의 추가 입력 UI. 없으면 생략. */
  renderParams?: (ctx: QuickModuleParamsContext) => ReactNode
  /** 같은 분석을 장비 여러 대에 한 번에 실행할 수 있는지(장비별로 달라지는 입력이 없을 때만 true). */
  multiDevice?: boolean
  /** 장비에 직접 접속하는 분석 — 실행 전 경고와 확인이 필요하다. */
  liveConnect?: boolean
  /** 이력 목록의 "기준" 칸에 보여줄 요약. 저장된 파라미터(백엔드 키)를 받는다. 없으면 "기준 없음". */
  describeParams?: (params: Record<string, unknown>) => string | null
  /** 저장된 파라미터를 실행 다이얼로그 입력값으로 되돌린다("같은 설정으로 다시 실행"). */
  paramsToValues?: (params: Record<string, unknown>) => Record<string, unknown>
  /** ctx.values로부터 실제 API 호출 파라미터를 구성. */
  buildParams: (ctx: QuickModuleParamsContext) => StartAnalysisParams
  /** 실행 전 검증. 에러 메시지 문자열을 반환하면 실행이 막히고 토스트로 표시된다. */
  validate?: (ctx: QuickModuleParamsContext) => string | null
  columns: (
    onRuleNameClick: (ruleName: string) => void,
    onPreviewClick: (row: Record<string, unknown>) => void,
    /** 결과의 장비 — 벤더별로 컬럼을 달리할 때 사용. 아직 로드 전이면 undefined. */
    device?: { vendor: string },
  ) => ColDef[]
  summary: (results: Record<string, unknown>[]) => string
  rowStyle?: (p: RowClassParams<Record<string, unknown>>) => RowStyle | undefined
  /** 결과 요약 아래에 놓이는 모듈 전용 패널(후보 추리기 등). */
  ResultPanel?: ComponentType<ResultPanelProps>
  downloadScript?: (
    results: Record<string, unknown>[],
    device: { name: string; vendor: string },
  ) => { filename: string; content: string } | null
}

/** 프로젝트 생성 → 여러 단계 순차 실행(위저드) → 완료의 프로젝트형 분석 모듈. 실행 다이얼로그에서 이름·장비를 받아 만든 뒤 상세 화면으로 간다. */
export interface ProjectAnalysisModule {
  kind: 'project'
  type: string  // module_type 값 (analysis_projects.module_type과 일치)
  label: string
  icon: LucideIcon
  description: string
  /** 만료·미사용 판단 기준일을 받는 모듈인지(만들 때 입력, 이력 '기준' 칸에 표시). */
  usesReferenceDate?: boolean
}

export type AnalysisModule = QuickAnalysisModule | ProjectAnalysisModule
