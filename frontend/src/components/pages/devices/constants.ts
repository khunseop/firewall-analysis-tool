
export const VENDOR_OPTIONS = [
  { code: 'paloalto', label: 'Palo Alto' },
  { code: 'ngf',      label: 'SECUI NGF' },
  { code: 'mf2',      label: 'SECUI MF2' },
  { code: 'mock',     label: 'Mock' },
]

export const VENDOR_BADGE: Record<string, string> = {
  paloalto: 'bg-orange-50 text-orange-700 border border-orange-100',
  ngf:      'bg-blue-50 text-blue-700 border border-blue-100',
  mf2:      'bg-cyan-50 text-cyan-800 border border-cyan-100',
  mock:     'bg-gray-50 text-gray-600 border border-gray-200',
}

export const STATUS_CONFIG: Record<string, { label: string; dot: string; text: string }> = {
  success:     { label: '완료',   dot: 'bg-status-ok-dot',             text: 'text-status-ok' },
  in_progress: { label: '진행중', dot: 'bg-ds-tertiary animate-pulse', text: 'text-ds-tertiary' },
  pending:     { label: '대기',   dot: 'bg-ds-outline',                text: 'text-ds-on-surface-variant' },
  failure:     { label: '실패',   dot: 'bg-status-danger',             text: 'text-status-danger' },
  error:       { label: '오류',   dot: 'bg-status-danger',             text: 'text-status-danger' },
}

/** 목록에서 숨기거나 표시할 수 있는 컬럼 — 처음에는 자주 보지 않는 컬럼만 숨긴다. */
export const HIDEABLE_COLUMNS = [
  { id: 'ha', label: 'HA Peer IP' },
  { id: 'model', label: '모델' },
  { id: 'group', label: '그룹' },
  { id: 'description', label: '설명' },
  { id: 'collect', label: '수집 옵션' },
  { id: 'threshold', label: '임계치' },
]
export const DEFAULT_HIDDEN_COLUMNS = ['model', 'description', 'collect']

export const STATUS_ORDER: Record<string, number> = {
  pending: 0, in_progress: 1, success: 2, failure: 3, error: 4,
}

/** 'auto' = 저장 시 null (OS 버전으로 자동 판단) */
export type SshHitCommandChoice = 'auto' | 'vsys_all' | 'vsys_name'

export const SSH_HIT_COMMAND_OPTIONS: { value: SshHitCommandChoice; label: string }[] = [
  { value: 'auto', label: '자동 (OS 버전 기준)' },
  { value: 'vsys_all', label: 'vsys all' },
  { value: 'vsys_name', label: 'vsys-name' },
]

export const toSshHitCommandChoice = (v: 'vsys_all' | 'vsys_name' | null | undefined): SshHitCommandChoice => v ?? 'auto'
export const fromSshHitCommandChoice = (v: SshHitCommandChoice) => (v === 'auto' ? null : v)

export interface DeviceFormData {
  name: string; ip_address: string; vendor: string; username: string
  password: string; password_confirm: string; ha_peer_ip: string
  model: string; model_manual: boolean; group: string; description: string; collect_last_hit_date: boolean
  collect_nat_rules: boolean
  use_ssh_for_last_hit_date: boolean
  ssh_hit_command_mode: SshHitCommandChoice
  ssh_hit_timeout: string
  hostname: string; hostname_manual: boolean; uptime: string
  multi_vsys: string; multi_vsys_manual: boolean
  serial_number: string; serial_number_manual: boolean
  os_name: string; os_version: string; os_version_manual: boolean; install_date: string
  location_region: string; location_building: string; location_floor: string; location_room: string
  location_x: string; location_y: string; location_z: string
  policy_threshold: string; policy_threshold_manual: boolean
  network_object_threshold: string; network_object_threshold_manual: boolean
  network_group_threshold: string; network_group_threshold_manual: boolean
  service_threshold: string; service_threshold_manual: boolean
  service_group_threshold: string; service_group_threshold_manual: boolean
}

export const DEFAULT_FORM: DeviceFormData = {
  name: '', ip_address: '', vendor: 'paloalto', username: '', password: '', password_confirm: '',
  ha_peer_ip: '', model: '', model_manual: false, group: '', description: '', collect_last_hit_date: true, collect_nat_rules: false, use_ssh_for_last_hit_date: false, ssh_hit_command_mode: 'auto', ssh_hit_timeout: '',
  hostname: '', hostname_manual: false, uptime: '',
  multi_vsys: '', multi_vsys_manual: false,
  serial_number: '', serial_number_manual: false,
  os_name: '', os_version: '', os_version_manual: false, install_date: '',
  location_region: '', location_building: '', location_floor: '', location_room: '',
  location_x: '', location_y: '', location_z: '',
  policy_threshold: '', policy_threshold_manual: false,
  network_object_threshold: '', network_object_threshold_manual: false,
  network_group_threshold: '', network_group_threshold_manual: false,
  service_threshold: '', service_threshold_manual: false,
  service_group_threshold: '', service_group_threshold_manual: false,
}

/** NAT 정책 수집을 지원하는 벤더 (백엔드 수집기가 export_nat_rules를 구현한 벤더) */
export const NAT_VENDORS = new Set(['paloalto', 'mock'])
