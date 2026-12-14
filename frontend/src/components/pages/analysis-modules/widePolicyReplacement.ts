import { Split } from 'lucide-react'
import type { ProjectAnalysisModule } from './types'

export const widePolicyReplacementModule: ProjectAnalysisModule = {
  kind: 'project',
  type: 'wide_policy_replacement',
  label: '광대역 정책 대체',
  icon: Split,
  description: '광대역 정책의 로그로 서비스별 분석정책을 만들어 광대역 정책을 미사용으로 만듭니다.',
}
