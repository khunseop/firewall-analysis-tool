/**
 * React Query 쿼리키 중앙 팩토리.
 *
 * 문자열 키를 파일마다 하드코딩하면 오타·무효화 누락 위험이 있으므로
 * 모든 queryKey / invalidateQueries 는 이 팩토리를 사용한다.
 */
export const queryKeys = {
  // 장비
  devices: ['devices'] as const,
  device: (deviceId: number | null | undefined) => ['device', deviceId] as const,
  exportTasksActive: ['export-tasks', 'active'] as const,

  // 객체 (다중 장비 목록 조회)
  networkObjects: (deviceIds: number[]) => ['network-objects', ...deviceIds] as const,
  networkGroups: (deviceIds: number[]) => ['network-groups', ...deviceIds] as const,
  services: (deviceIds: number[]) => ['services', ...deviceIds] as const,
  serviceGroups: (deviceIds: number[]) => ['service-groups', ...deviceIds] as const,
  // Objects 페이지 전용 — ObjectDetailModal/PolicyDetailModal이 networkObjects([id])에 배열을 그대로 캐시하므로 키를 분리한다.
  objectsList: (tab: string, deviceIds: number[]) => ['objects-list', tab, ...deviceIds] as const,
  objectSearch: (tab: string, expr: string, deviceIds: number[]) => ['object-search', tab, expr, ...deviceIds] as const,
  objectUsageCounts: (deviceIds: number[]) => ['object-usage-counts', ...deviceIds] as const,
  objectDetail: (deviceId: number, name: string) => ['object-detail', deviceId, name] as const,

  // 정책
  policySearch: (req: unknown) => ['policy-search', req] as const,
  natRules: (deviceIds: number[]) => ['nat-rules', ...deviceIds] as const,
  policiesRaw: (deviceId: number | null | undefined) => ['policies-raw', deviceId] as const,
  policyHistory: (deviceId: number, ruleName: string) => ['policy-history', deviceId, ruleName] as const,
  policyDiff: (deviceId: number | null, fromSyncId: number | null, toSyncId: number | null) =>
    ['policy-diff', deviceId, fromSyncId, toSyncId] as const,
  syncHistory: (deviceId: number | null) => ['sync-history', deviceId] as const,
  policyBuilderPreviewOrder: (deviceId: number | null | undefined) => ['policy-builder-preview-order', deviceId] as const,
  policyBuilderPendingChanges: (deviceId: number | null | undefined) => ['policy-builder-pending-changes', deviceId] as const,
  // 대시보드 '할 일' — 장비별 변경 계획 건수
  policyBuilderPendingSummary: ['policy-builder-pending-summary'] as const,
  policyBuilderPlanRisk: (deviceId: number | null | undefined, signature: string) => ['policy-builder-plan-risk', deviceId, signature] as const,
  policyBuilderNgfCheck: (deviceId: number, signature: string, onlyMine: boolean) => ['policy-builder-ngf-check', deviceId, signature, onlyMine] as const,
  policyCompare: (deviceId: number, aId: number, bIds: number[], applyPending: boolean) => ['policy-compare', deviceId, aId, bIds, applyPending] as const,
  policyBuilderObjectGaps: (deviceId: number | null, rows: unknown) => ['policy-builder-object-gaps', deviceId, rows] as const,

  // 분석
  analysisTasks: ['analysis-tasks'] as const,
  analysisTasksList: (search: string, typeFilter: string, statusFilter: string, page: number) =>
    ['analysis-tasks', search, typeFilter, statusFilter, page] as const,
  analysisTask: (taskId: number | string | undefined) => ['analysis-task', taskId] as const,
  analysisTaskResult: (taskId: number | string | undefined) => ['analysis-task-result', taskId] as const,
  analysisProjects: (moduleType: string) => ['analysis-projects', moduleType] as const,
  analysisProject: (projectId: number | string | undefined) => ['analysis-project', projectId] as const,
  analysisProjectTasks: (projectId: number | string | undefined) => ['analysis-project-tasks', projectId] as const,

  // 대시보드 · 통계
  dashboardStats: ['dashboard-stats'] as const,
  changeStats: (...args: unknown[]) => ['change-stats', ...args] as const,
  objectCountHistory: (...args: unknown[]) => ['object-count-history', ...args] as const,

  // 삭제 워크플로우
  deletionWorkflowTasks: ['deletion-workflow-tasks'] as const,
  deletionWorkflowConfig: ['deletion-workflow-config'] as const,
  // deletionWorkflowConfig 접두어 아래에 둬서 설정을 무효화하면 이력도 함께 다시 읽는다
  deletionWorkflowConfigHistory: ['deletion-workflow-config', 'history'] as const,
  deletionWorkflowConfigVersion: (version: number) => ['deletion-workflow-config', 'history', version] as const,

  // 광대역 정책 대체
  widePolicyProject: (projectId: number) => ['wide-policy-project', projectId] as const,
  widePolicyResult: (projectId: number) => ['wide-policy-result', projectId] as const,
  widePolicyNgfCheck: (projectId: number, resultKey: string) => ['wide-policy-ngf-check', projectId, resultKey] as const,
  widePolicyServiceGroups: ['wide-policy-service-groups'] as const,
  widePolicyPolicies: (projectId: number, q: string) => ['wide-policy-policies', projectId, q] as const,

  // 기타
  schedules: ['schedules'] as const,
  settings: ['settings'] as const,
  systemDashboardUrl: ['settings', 'system-dashboard-url'] as const,
  users: ['users'] as const,
  me: ['auth', 'me'] as const,
  accessControl: ['access-control'] as const,
  notifications: (tab: string, search: string, dateFrom: string, dateTo: string) =>
    ['notifications', tab, search, dateFrom, dateTo] as const,
  /** 상단 메뉴의 새 알림 표시용 — 가장 최근 작업 알림 1건 */
  notificationsLatest: ['notifications', 'latest'] as const,
}
