import { apiClient } from './client'

export interface AccessRule {
  cidr: string
  description: string
  created_by?: string | null
  created_at?: string | null
}

export interface AccessControlConfig {
  enabled: boolean
  rules: AccessRule[]
  /** 서버가 본 지금 접속 IP */
  my_ip: string | null
  /** 서버 설정으로 제한이 해제된 상태 */
  emergency_disabled: boolean
  max_rules: number
}

export const getAccessControl = async (): Promise<AccessControlConfig> => {
  const res = await apiClient.get<AccessControlConfig>('/access-control')
  return res.data
}

export const updateAccessControl = async (payload: { enabled: boolean; rules: { cidr: string; description: string }[] }): Promise<AccessControlConfig> => {
  const res = await apiClient.put<AccessControlConfig>('/access-control', payload)
  return res.data
}
