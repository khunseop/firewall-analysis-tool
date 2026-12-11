import type { ProjectFileState } from '@/api/analysisProjects'

/** 실행 전에 있어야 하는 파일. options 중 하나만 있으면 된다(slot 없으면 그 단계의 결과 파일). */
export interface TaskRequirement {
  label: string
  options: { taskId: number; slot?: string }[]
}

export interface TaskMeta {
  step: number
  id: number
  name: string
  description: string
  externalInputs?: { slot: string; label: string; required: boolean; hint?: string }[]
  autoFromDb?: boolean
  /** 백엔드 core/input_resolver.py의 필수 입력과 같아야 한다 */
  requires?: TaskRequirement[]
}

const out = (taskId: number, label: string): TaskRequirement => ({ label, options: [{ taskId }] })
const DB_EXPORT = out(0, '데이터 추출')

export const PHASE1_TASKS: TaskMeta[] = [
  { step: 1, id: 2,  name: '신청정보 파싱',       description: '정책명·설명란에서 신청번호와 신청 정보를 읽어 정책마다 붙입니다.',
    requires: [DB_EXPORT] },
  { step: 2, id: 3,  name: '중복정책 분석',       description: '이 장비의 중복 정책 분석 결과를 Excel로 만듭니다. 분석 이력이 없으면 먼저 분석을 실행합니다.', autoFromDb: true },
  { step: 3, id: 4,  name: '중복결과 파싱',       description: '중복 정책 결과에도 같은 방식으로 신청 정보를 붙입니다.',
    requires: [out(3, '중복정책 분석')] },
  { step: 4, id: 5,  name: 'MIS ID 매핑',        description: '정책에 MIS ID를 붙입니다. CSV를 올리지 않으면 이 단계는 건너뜁니다.',
    externalInputs: [{ slot: 'external_1', label: 'MIS CSV 파일', required: false,
      hint: '필요 컬럼: ruleset_id, mis_id (CSV, UTF-8 또는 CP949 인코딩)' }],
    requires: [out(2, '신청정보 파싱'), { label: 'MIS CSV 업로드', options: [{ taskId: 5, slot: 'external_1' }] }] },
  { step: 5, id: 6,  name: '신청번호 추출',       description: '정책에 붙은 신청번호를 중복 없이 뽑습니다. GSAMS에서 신청 정보를 조회할 때 쓰는 목록입니다.',
    requires: [{ label: '신청정보 파싱', options: [{ taskId: 5 }, { taskId: 2 }] }] },
]

export const PHASE2_TASKS: TaskMeta[] = [
  { step: 1, id: 7,  name: '신청정보 가공 (GSAMS)',   description: 'GSAMS에서 받은 신청 정보 Excel을 정리합니다.',
    externalInputs: [{ slot: 'external_1', label: 'GSAMS Excel 파일', required: true }],
    requires: [{ label: 'GSAMS Excel 업로드', options: [{ taskId: 7, slot: 'external_1' }] }] },
  { step: 2, id: 8,  name: '신청정보 매핑',           description: '정책마다 GSAMS 신청 정보(신청자·기간 등)를 붙입니다.',
    requires: [{ label: '신청정보 파싱', options: [{ taskId: 5 }, { taskId: 2 }] }, out(7, '신청정보 가공')] },
  { step: 3, id: 9,  name: '자동연장 날짜 업데이트',  description: '자동연장된 신청을 찾아 정책의 만료일을 연장된 날짜로 바꿉니다.',
    requires: [out(8, '신청정보 매핑'), out(7, '신청정보 가공')] },
  { step: 4, id: 10, name: '예외처리',                description: '삭제하면 안 되는 정책(인프라·특수 용도 등)을 예외로 분류합니다. 장비 벤더에 맞는 규칙을 자동으로 고릅니다.',
    requires: [out(9, '자동연장 날짜 업데이트')] },
  { step: 5, id: 12, name: '사용이력 반영',           description: '정책마다 사용 여부와 미사용 일수를 붙입니다.',
    externalInputs: [{ slot: 'external_1', label: '사용이력 파일', required: false,
      hint: '필요 컬럼: Rule Name(필수) + 미사용여부 또는 Unused Days. Policies 페이지의 "사용이력" 내보내기 파일을 그대로 사용 가능합니다.' }],
    requires: [out(10, '예외처리')] },
  { step: 6, id: 13, name: '하단 최신정책 검증',     description: '같은 신청번호의 정책 중 가장 최근 정책이 아래쪽에 있는지 확인해 분류합니다.',
    requires: [out(12, '사용이력 반영')] },
  { step: 7, id: 14, name: '중복정책 분류',           description: '중복 정책을 공지 대상과 삭제 대상으로 나눕니다.',
    requires: [out(4, '중복결과 파싱'), out(13, '하단 최신정책 검증')] },
  { step: 8, id: 15, name: '중복 만료셋 예외처리',   description: '모두 만료됐거나, 지우면 차단이 생기는 중복 묶음을 예외로 뺍니다.',
    requires: [out(13, '하단 최신정책 검증'), out(14, '중복정책 분류')] },
  { step: 9, id: 16, name: '중복정책 상태 업데이트', description: '중복 분류 결과를 정책 파일의 중복 여부에 반영합니다.',
    requires: [out(13, '하단 최신정책 검증'), { label: '중복정책 분류', options: [{ taskId: 15 }, { taskId: 14 }] }] },
  { step: 10, id: 17, name: '중복 예외 반영',        description: '설정 화면의 중복 정책 예외 목록을 정책 파일에 반영합니다.',
    requires: [out(16, '중복정책 상태 업데이트')] },
  { step: 11, id: 18, name: '공지대상 분류',          description: '정책마다 공지 대상 여부를 붙여 최종본을 만듭니다.',
    requires: [out(17, '중복 예외 반영')] },
]

export const PHASE3_TASKS: TaskMeta[] = [
  { step: 1, id: 19, name: '자동연장예외파일 생성', description: '장기 미사용·중복 삭제·중복 공지 결과에서, 자동연장 예외를 요청할 신청번호를 뽑습니다.',
    requires: [out(18, '공지대상 분류'), out(14, '중복정책 분류'), out(7, '신청정보 가공')] },
]

// Phase 1 + Phase 2 + Phase 3 실행 순서 (Task 0, 1은 별도)
export const EXECUTION_ORDER = [2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 15, 16, 17, 18, 19]
export const ALL_TASK_META = [...PHASE1_TASKS, ...PHASE2_TASKS, ...PHASE3_TASKS]

// ── 유틸 ─────────────────────────────────────────────────────────────────────

export { saveBlob as triggerDownload } from '@/api/client'

// 예외처리(10)는 SECUI 장비면 11번으로 결과가 저장된다 (백엔드 auto_run.DONE_ALIASES와 같음)
const OUTPUT_ALIASES: Record<number, number[]> = { 10: [10, 11] }
const outputIdsOf = (taskId: number) => OUTPUT_ALIASES[taskId] ?? [taskId]

export function getOutputFiles(files: ProjectFileState[], taskId: number) {
  const ids = outputIdsOf(taskId)
  return files.filter((f) => ids.includes(f.task_id) && f.slot.startsWith('output_'))
}

export function hasOutput(files: ProjectFileState[], taskId: number) {
  return getOutputFiles(files, taskId).length > 0
}

/** 아직 없는 선행 파일. 비어 있으면 실행할 수 있다. */
export function missingRequirements(task: TaskMeta, files: ProjectFileState[]): TaskRequirement[] {
  return (task.requires ?? [])
    .filter((r) => !r.options.some((o) => (o.slot ? !!getExternalFile(files, o.taskId, o.slot) : hasOutput(files, o.taskId))))
}

/** MIS CSV 없이 뒤 단계가 진행돼 건너뛴 것으로 볼 수 있는 단계 */
export function isSkipped(task: TaskMeta, files: ProjectFileState[]): boolean {
  return task.id === 5 && !hasOutput(files, 5) && !getExternalFile(files, 5, 'external_1') && hasOutput(files, 6)
}

export function getExternalFile(files: ProjectFileState[], taskId: number, slot: string) {
  return files.find((f) => f.task_id === taskId && f.slot === slot)
}

export function getDownstreamTaskIds(fromTaskId: number): number[] {
  const idx = EXECUTION_ORDER.indexOf(fromTaskId)
  if (idx === -1) return []
  return EXECUTION_ORDER.slice(idx + 1)
}

export function formatElapsed(ms: number): string {
  if (ms < 1000) return `${ms}ms`
  if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`
  return `${Math.floor(ms / 60000)}분 ${Math.floor((ms % 60000) / 1000)}s`
}

// ── 컴포넌트: 외부 파일 업로드 ───────────────────────────────────────────────
