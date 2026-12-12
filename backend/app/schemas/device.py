from pydantic import BaseModel, Field, ConfigDict
from typing import Literal, Optional
from datetime import datetime, date

# Base schema for device attributes
class DeviceBase(BaseModel):
    name: str
    ip_address: str
    vendor: str
    username: str
    description: Optional[str] = None
    ha_peer_ip: Optional[str] = None
    use_ssh_for_last_hit_date: Optional[bool] = False
    ssh_hit_command_mode: Optional[Literal["vsys_all", "vsys_name"]] = None
    ssh_hit_timeout: Optional[int] = Field(default=None, ge=30, le=21600)
    collect_last_hit_date: Optional[bool] = True
    collect_nat_rules: Optional[bool] = False
    model: Optional[str] = None
    model_manual: Optional[bool] = False
    group: Optional[str] = None

    # 상세 정보 — manual=True면 수기 입력값 유지, False(기본값)면 동기화 시 자동 수집값으로 갱신
    hostname: Optional[str] = None
    hostname_manual: Optional[bool] = False
    uptime: Optional[str] = None
    multi_vsys: Optional[str] = None
    multi_vsys_manual: Optional[bool] = False
    serial_number: Optional[str] = None
    serial_number_manual: Optional[bool] = False
    os_name: Optional[str] = None
    os_version: Optional[str] = None
    os_version_manual: Optional[bool] = False
    install_date: Optional[date] = None

    # 설치 위치
    location_region: Optional[str] = None
    location_building: Optional[str] = None
    location_floor: Optional[str] = None
    location_room: Optional[str] = None
    location_x: Optional[str] = None
    location_y: Optional[str] = None
    location_z: Optional[str] = None

    # 객체 수 임계치 — manual=True면 수기 입력값 유지, False(기본값)면 동기화 시 자동 수집값으로 갱신
    policy_threshold: Optional[int] = None
    policy_threshold_manual: Optional[bool] = False
    network_object_threshold: Optional[int] = None
    network_object_threshold_manual: Optional[bool] = False
    network_group_threshold: Optional[int] = None
    network_group_threshold_manual: Optional[bool] = False
    service_threshold: Optional[int] = None
    service_threshold_manual: Optional[bool] = False
    service_group_threshold: Optional[int] = None
    service_group_threshold_manual: Optional[bool] = False

# Schema for creating a new device
class DeviceCreate(DeviceBase):
    password: str
    password_confirm: str

# Schema for updating an existing device (모든 필드 optional — PATCH 스타일 부분 업데이트 지원)
class DeviceUpdate(BaseModel):
    name: Optional[str] = None
    ip_address: Optional[str] = None
    vendor: Optional[str] = None
    username: Optional[str] = None
    description: Optional[str] = None
    ha_peer_ip: Optional[str] = None
    use_ssh_for_last_hit_date: Optional[bool] = None
    ssh_hit_command_mode: Optional[Literal["vsys_all", "vsys_name"]] = None
    ssh_hit_timeout: Optional[int] = Field(default=None, ge=30, le=21600)
    collect_last_hit_date: Optional[bool] = None
    collect_nat_rules: Optional[bool] = None
    model: Optional[str] = None
    model_manual: Optional[bool] = None
    group: Optional[str] = None
    password: Optional[str] = None
    password_confirm: Optional[str] = None

    hostname: Optional[str] = None
    hostname_manual: Optional[bool] = None
    uptime: Optional[str] = None
    multi_vsys: Optional[str] = None
    multi_vsys_manual: Optional[bool] = None
    serial_number: Optional[str] = None
    serial_number_manual: Optional[bool] = None
    os_name: Optional[str] = None
    os_version: Optional[str] = None
    os_version_manual: Optional[bool] = None
    install_date: Optional[date] = None

    location_region: Optional[str] = None
    location_building: Optional[str] = None
    location_floor: Optional[str] = None
    location_room: Optional[str] = None
    location_x: Optional[str] = None
    location_y: Optional[str] = None
    location_z: Optional[str] = None

    policy_threshold: Optional[int] = None
    policy_threshold_manual: Optional[bool] = None
    network_object_threshold: Optional[int] = None
    network_object_threshold_manual: Optional[bool] = None
    network_group_threshold: Optional[int] = None
    network_group_threshold_manual: Optional[bool] = None
    service_threshold: Optional[int] = None
    service_threshold_manual: Optional[bool] = None
    service_group_threshold: Optional[int] = None
    service_group_threshold_manual: Optional[bool] = None

# Schema for reading device data (from DB)
class Device(DeviceBase):
    id: int
    last_sync_at: Optional[datetime] = None
    last_sync_status: Optional[str] = None
    last_sync_step: Optional[str] = None
    sync_requested_by_user_id: Optional[int] = None
    sync_requested_by_username: Optional[str] = None

    # 대시보드 통계 캐시 (읽기 전용 — 동기화 완료 시 서버에서 갱신)
    cached_policies: Optional[int] = None
    cached_active_policies: Optional[int] = None
    cached_disabled_policies: Optional[int] = None
    cached_network_objects: Optional[int] = None
    cached_network_groups: Optional[int] = None
    cached_services: Optional[int] = None
    cached_service_groups: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)

class DeviceSyncStatus(BaseModel):
    last_sync_at: Optional[datetime] = None
    last_sync_status: Optional[str] = None
    last_sync_step: Optional[str] = None
    sync_requested_by_user_id: Optional[int] = None
    sync_requested_by_username: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class DeviceStats(BaseModel):
    """장비별 통계 정보"""
    id: int
    name: str
    vendor: str
    ip_address: str
    model: Optional[str] = None
    os_version: Optional[str] = None
    policies: int = 0
    active_policies: int = 0
    disabled_policies: int = 0
    network_objects: int = 0
    network_groups: int = 0
    services: int = 0
    service_groups: int = 0
    sync_status: Optional[str] = None
    sync_step: Optional[str] = None
    sync_time: Optional[datetime] = None
    policy_threshold: Optional[int] = None
    network_object_threshold: Optional[int] = None
    network_group_threshold: Optional[int] = None
    service_threshold: Optional[int] = None
    service_group_threshold: Optional[int] = None


class DashboardStatsResponse(BaseModel):
    """대시보드 통계 응답"""
    total_devices: int
    active_devices: int
    total_policies: int
    total_active_policies: int
    total_disabled_policies: int
    total_network_objects: int
    total_network_groups: int
    total_services: int
    total_service_groups: int
    device_stats: list[DeviceStats]
